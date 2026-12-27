using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Interop;
using System.Windows.Media;

public static class Recorder
{
    const string Title = "Demiglace  /  Replay";
    [StructLayout(LayoutKind.Sequential)]
    struct Bounds { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")]
    static extern bool GetWindowRect(IntPtr window, out Bounds rect);
    [DllImport("user32.dll")]
    static extern IntPtr WindowFromPoint(System.Drawing.Point point);

    [STAThread]
    static int Main(string[] args) => Run(() => Task.FromResult(int.Parse(args[0])));

    public static int Run(Func<Task<int>> launch, Func<string,Func<bool>,Task>? invoke = null)
    {
        var app = new Application { ShutdownMode = ShutdownMode.OnExplicitShutdown };
        app.Startup += async (_,_) => {
            try { await Exercise(await launch(), invoke); app.Shutdown(0); }
            catch (Exception e) { Console.Error.WriteLine(e); app.Shutdown(1); }
        };
        return app.Run();
    }

    static async Task Exercise(int pid, Func<string,Func<bool>,Task>? invoke)
    {
        using var process = Process.GetProcessById(pid);
        var root = Path.GetFullPath("subject");
        if (process.MainModule?.FileName != Path.Combine(root,"Fixture.exe"))
            throw new InvalidOperationException("Unexpected subject");
        var trial = File.ReadAllLines(Path.Combine(root,"trial.txt"));
        var result = Path.Combine(root, Guid.Parse(trial[0]).ToString("N")+".txt");
        if (!process.WaitForInputIdle(3000)) throw new TimeoutException();
        for (int i=0; i<60 && process.MainWindowTitle!=Title; ++i)
        {
            await Task.Delay(50);
            process.Refresh();
        }
        var hwnd = process.MainWindowHandle;
        if (process.MainWindowTitle!=Title || hwnd==IntPtr.Zero) throw new InvalidOperationException("No window");
        var epoch = DateTimeOffset.UtcNow;
        var clock = Stopwatch.StartNew();
        var capture = new Capture(process, hwnd, clock);
        var recording = Task.Run(capture.Record);
        await Task.WhenAny(recording,capture.Ready.Task).WaitAsync(TimeSpan.FromSeconds(4));
        if (recording.IsCompleted) await recording;
        await Task.Delay(200);

        async Task Invoke(string id)
        {
            capture.Desktop.Check();
            var window = AutomationElement.FromHandle(hwnd);
            if (window.Current.ProcessId!=pid || window.Current.Name!=Title)
                throw new InvalidOperationException("Window changed");
            var controls = window.FindAll(TreeScope.Descendants,
                new PropertyCondition(AutomationElement.AutomationIdProperty,id));
            if (controls.Count!=1 || !controls[0].Current.IsEnabled || controls[0].Current.ProcessId!=pid ||
                controls[0].Current.ControlType!=ControlType.Button || !capture.Bound() || recording.IsCompleted)
                throw new InvalidOperationException("Control unavailable");
            if (invoke != null)
            {
                await invoke(id, () => {
                    capture.Desktop.Check();
                    return !recording.IsCompleted && capture.Bound() &&
                        clock.ElapsedMilliseconds < Capture.MaxDurationMs - 1800;
                });
                return;
            }
            capture.Desktop.Check();
            ((InvokePattern)controls[0].GetCurrentPattern(InvokePattern.Pattern)).Invoke();
        }

        var reset = clock.ElapsedMilliseconds;
        await Invoke("ResetFixture");
        var resetDone = clock.ElapsedMilliseconds;
        await Task.Delay(350);
        if (!GetWindowRect(hwnd, out var bounds)) throw new InvalidOperationException();
        var cover = new Window {
            Title=Title, WindowStyle=WindowStyle.None, Background=Brushes.Magenta,
            ShowInTaskbar=false, ShowActivated=false, Topmost=true, ResizeMode=ResizeMode.NoResize
        };
        var other = new WindowInteropHelper(cover).EnsureHandle();
        var scale = VisualTreeHelper.GetDpi(cover);
        cover.Left = bounds.Left/scale.DpiScaleX;
        cover.Top = bounds.Top/scale.DpiScaleY;
        cover.Width = (bounds.Right-bounds.Left)/scale.DpiScaleX;
        cover.Height = (bounds.Bottom-bounds.Top)/scale.DpiScaleY;
        cover.Show();
        var middle = new System.Drawing.Point((bounds.Left+bounds.Right)/2,(bounds.Top+bounds.Bottom)/2);
        await Task.Delay(200);
        void CheckCover()
        {
            capture.Desktop.Check();
            if (WindowFromPoint(middle)!=other) throw new InvalidOperationException("Overlay not covering target");
        }
        CheckCover();
        var invoked = clock.ElapsedMilliseconds;
        await Invoke("SaveFixture");
        var saveDone = clock.ElapsedMilliseconds;
        for (int i=0; i<80 && !File.Exists(result) && !process.HasExited; ++i)
        {
            await Task.Delay(40);
            CheckCover();
        }
        var observed = clock.ElapsedMilliseconds;
        string? outcome = null;
        if (trial[1]=="Exit")
        {
            if (!process.HasExited || File.Exists(result))
                throw new InvalidOperationException("Unexpected exit");
        }
        else
        {
            string expected = trial[1]=="Original" ? "保存失敗  ·  Draft title is empty." : "保存完了  ·  無題";
            outcome = File.ReadAllLines(result)[0];
            if (outcome!=expected) throw new InvalidOperationException("Unexpected result");
            await Task.Delay(650);
            CheckCover();
            if (!capture.Bound() || !process.CloseMainWindow()) throw new InvalidOperationException("Close failed");
            await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(2));
        }
        if (clock.ElapsedMilliseconds>5000)
            Console.Error.WriteLine($"Reset {reset}-{resetDone}, save {invoked}-{saveDone}, observed {observed} ms");
        // Closing GPU resources can outlive the process. Do not append that delay to the movie.
        var end = clock.ElapsedMilliseconds;
        if (capture.Bound()) throw new InvalidOperationException("Target still bound");
        try
        {
            var finished = await Task.WhenAny(recording,capture.Flushed.Task)
                .WaitAsync(TimeSpan.FromMilliseconds(Math.Max(1, Capture.MaxDurationMs-end)));
            await finished;
            if (!capture.Flushed.Task.IsCompletedSuccessfully) throw new InvalidDataException("Incomplete recording");
        }
        catch (TimeoutException)
        {
            Console.Error.WriteLine($"Capture timed out at {capture.Stage}, subject exit at {end}ms");
            throw;
        }
        // The caller waits for this process to exit before validating the closed file.
        var deferred = await Task.WhenAny(recording,Task.Delay(1000)) != recording;
        if (!deferred) await recording;
        else Console.Error.WriteLine("Capture teardown deferred to process exit");
        var teardownMs = clock.ElapsedMilliseconds-end;
        if (teardownMs>500) Console.Error.WriteLine($"Capture teardown took {teardownMs}ms");
        CheckCover();
        if (capture.Bound()) throw new InvalidOperationException("Rebound to another window");
        cover.Close();
        capture.Desktop.Check();
        File.WriteAllText("timing.json",JsonSerializer.Serialize(new {
            epoch, outcome, capture.Width, capture.Height, capture.Times, invoked, observed, end, teardownMs, deferred
        }));
    }
}
