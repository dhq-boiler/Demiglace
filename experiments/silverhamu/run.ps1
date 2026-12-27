#Requires -Version 7.0
[CmdletBinding()]
param([switch]$Docker, [switch]$Adoption)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$false
Push-Location $PSScriptRoot
$run=[guid]::NewGuid().ToString('N')
$work=[IO.Path]::GetFullPath("$PSScriptRoot/../../artifacts/silver-$run")
New-Item -ItemType Directory $work | Out-Null
Write-Host "Output: $work"
function Confirm-Exit([string]$step) {
    if($LASTEXITCODE -ne 0){ throw "$step failed ($LASTEXITCODE)" }
}
function Invoke-Embedded([string]$mode,[string]$file){
    dotnet bin/Release/net10.0/Check.dll $mode "$work/$file.ndb"
    Confirm-Exit $mode
}
function Start-TestServer {
    docker run -d --name $svc --network none --memory 2g -v "${vol}:/data" --entrypoint sh $img -c 'umask 077; head -c 32 /dev/urandom | base64 > /tmp/token; exec /app/silverhamu-server --db /data/probe.ndb --token-file /tmp/token --sql-host /host/SilverHamu.Sql.Host --max-retained-bytes 536870912 --max-buffer-bytes 134217728'
    Confirm-Exit start
    for($i=0;$i -lt 60;$i++){
        Start-Sleep -Milliseconds 500
        if((docker logs $svc 2>&1 | Out-String) -match 'server ready'){return}
    }
    throw 'Server did not start'

}
function Invoke-TcpCheck([string]$mode) {
    docker exec $svc dotnet Check.dll tcp $mode
    Confirm-Exit $mode
}
try {
    if(!$Docker){
        cargo build --manifest-path ../../../SilverHamu/Cargo.toml --locked --release --lib
        Confirm-Exit cargo
        dotnet build -c Release -v:q
        Confirm-Exit build
        if ($Adoption) {
            Invoke-Embedded schema schema
            Invoke-Embedded budget tiny
            Invoke-Embedded seed large
            Invoke-Embedded edit large
            Invoke-Embedded load large
            Invoke-Embedded wide wide
            return
        }
        $failed=@()
        try {Invoke-Embedded seed single} catch {$failed+='single'; Write-Warning $_}
        Invoke-Embedded scan single
        Invoke-Embedded inspect single
        Invoke-Embedded init split
        Invoke-Embedded contracts split
        Invoke-Embedded load split
        try {Invoke-Embedded split split} catch {$failed+='split'; Write-Warning $_}
        Invoke-Embedded scan split
        if($failed){throw "Failed storage tests: $failed"}
        return
    }
    $vol="demiglace-probe-$run"
    $svc="$vol-svc"
    $img="demiglace-silver-test:$run"
    $s=(Resolve-Path ../../../SilverHamu).Path
    $ctx=Join-Path $work 'context'
    New-Item -Type Directory "$ctx/probe","$ctx/dotnet" | Out-Null
    Copy-Item "$s/Cargo.toml","$s/Cargo.lock","$s/src" -Destination $ctx -Recurse
    Copy-Item "$s/dotnet/NewDbmsDatabase.cs" "$ctx/dotnet"
    foreach($name in 'SilverHamu.Sql','SilverHamu.Sql.Host'){
     New-Item -Type Directory "$ctx/dotnet/$name" | Out-Null
     Copy-Item "$s/dotnet/$name/*.cs","$s/dotnet/$name/*.csproj" "$ctx/dotnet/$name"
    }
    New-Item -Type Directory "$ctx/clients/dotnet/SilverHamu.Client" | Out-Null
    Copy-Item "$s/clients/dotnet/SilverHamu.Client/*.cs","$s/clients/dotnet/SilverHamu.Client/*.csproj" "$ctx/clients/dotnet/SilverHamu.Client"
    Copy-Item *.cs,*.csproj "$ctx/probe"
    Copy-Item Dockerfile $ctx
    docker build -t $img $ctx
    Confirm-Exit build
    docker volume create $vol
    Confirm-Exit volume
    try {
        if ($Adoption) {
            docker run --rm --network none -v "${vol}:/data" $img seed /data/probe.ndb
            Confirm-Exit seed
            Start-TestServer
            Invoke-TcpCheck queue
            Invoke-TcpCheck load
            Invoke-TcpCheck concurrent
            docker exec -d $svc sh -c 'dotnet Check.dll tcp pending > /tmp/pending.log 2>&1'
            Confirm-Exit pending
            for ($k=0;$k -lt 40;$k++) {
                Start-Sleep -Milliseconds 300
                if ((docker exec $svc cat /tmp/pending.log) -match '^PENDING$') {break}
            }
            if ($k -eq 40) {throw 'No uncommitted insert observed'}
            docker kill --signal KILL $svc
            Confirm-Exit kill
            docker rm $svc
            Confirm-Exit remove
            Start-TestServer
            Invoke-TcpCheck recovered
            docker stop $svc
            Confirm-Exit stop
            docker run --rm --network none -v "${vol}:/data" $img recovered /data/probe.ndb
            Confirm-Exit recovered
            return
        }
        docker run --rm --network none -v "${vol}:/data" $img init /data/probe.ndb
        Confirm-Exit init
        Start-TestServer
        Invoke-TcpCheck queue
        Invoke-TcpCheck split
        Invoke-TcpCheck load
        docker stop $svc
        Confirm-Exit stop
        docker rm $svc
        Confirm-Exit remove
        Start-TestServer
        Invoke-TcpCheck verify
        $name="$vol-crash"
        function Invoke-ProbeContainer([string]$mode){
         docker run --rm --network none -v "${vol}:/data" $img $mode /data/crash.ndb issuesOnly
         if ($LASTEXITCODE) {throw $mode}
        }
        Invoke-ProbeContainer init
        Invoke-ProbeContainer contracts
        docker run -d --name $name --network none -v "${vol}:/data" $img crash /data/crash.ndb
        for ($k=0;$k -lt 20;$k++){
         Start-Sleep -Milliseconds 300
         if((docker logs $name) -match 'READY'){break}
        }
        if($k -eq 20){throw 'crash not ready'}
        docker kill --signal KILL $name
        Confirm-Exit kill
        docker rm $name
        Invoke-ProbeContainer check
        Invoke-ProbeContainer restore
        docker run --rm --network none -v "${vol}:/data" $img seed /data/single.ndb
        $status=$LASTEXITCODE
        docker run --rm --network none -v "${vol}:/data" $img scan /data/single.ndb
        Confirm-Exit scan
        if($status){throw 'Single table failed'}
    } finally {
        docker rm -f $svc "$vol-crash" 2>$null | Out-Null
        docker volume rm $vol
        docker image rm $img
    }
} finally { Pop-Location }

