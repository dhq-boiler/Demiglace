record LogoEdit(int Revision,byte[]? Pixels,bool Remove=false);
record LogoData(int Revision,byte[]? Pixels);

sealed partial class Store
{
    public LogoData ReadLogo(Guid id,Human actor)
    {
        var project=Find(id,actor.Id);
        if(!project.HasLogo)return new(project.LogoRevision,null);
        var data=Load<LogoData>($"project-logo/{id}");
        if(data?.Revision!=project.LogoRevision || data.Pixels?.Length!=96*96*4)throw new Denied(409);
        return data;
    }

    public LogoData WriteLogo(Guid id,Human actor,LogoEdit input)
    {
        var project=Require(id,actor.Id,"manage");
        if(project.LogoRevision!=input.Revision)throw new Denied(409);
        // Fixed RGBA avoids retaining uploaded files, metadata or executable image formats.
        if(input.Remove ? input.Pixels!=null || !project.HasLogo : input.Pixels?.Length!=96*96*4)
            throw new Denied(400);
        var next=new LogoData(checked(input.Revision+1),input.Pixels);
        Save($"project-logo/{id}",next);
        Save($"project/{id}",project with {LogoRevision=next.Revision,HasLogo=!input.Remove});
        Log(id,actor.Id,input.Remove?"project.logo.remove":"project.logo.set",id,$"v{next.Revision}");
        return next;
    }
}
