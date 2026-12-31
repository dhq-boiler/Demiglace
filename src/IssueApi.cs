static partial class AccessApi
{
    static void MapIssues(RouteGroupBuilder group)
    {
        group.MapGet("/{id:guid}/assignee-flow",(HttpContext c,Guid id)=>
            Results.Ok(Db(c).AssigneeWorkflow(id,Actor(c))));
        group.MapPut("/{id:guid}/assignee-flow",(HttpContext c,Guid id,AssigneeFlow input)=>
            Results.Ok(Db(c).AssigneeWorkflow(id,Actor(c),input)));
        group.MapPut("/{id:guid}/assignee-flow/requirement",(HttpContext c,Guid id,AssigneeRequirementEdit edit)=>
            Results.Ok(Db(c).ConfigureAssigneeRequirement(id,Actor(c),edit)));
        group.MapGet("/{id:guid}/issue-flow",(HttpContext c,Guid id)=>
            Results.Ok(Db(c).ReadFlow(id,Actor(c).Id)));
        group.MapPut("/{id:guid}/issue-flow",(HttpContext c,Guid id,IssueFlow input)=>
            Results.Ok(Db(c).SaveFlow(id,Actor(c).Id,input)));
        var routes = group.MapGroup("/{id:guid}/issues");
        MapAutomaticTriage(group, routes);
        group.MapGet("/{id:guid}/tags/triage",(HttpContext c,Guid id)=>
            Results.Ok(Db(c).TagTriage(id,Actor(c))));
        group.MapPut("/{id:guid}/tags/triage",(HttpContext c,Guid id,TagTriageEdit input)=>
            Results.Ok(Db(c).TagTriage(id,Actor(c),input)));
        group.MapGet("/{id:guid}/tags", (HttpContext c, Guid id) =>
            Results.Ok(Db(c).ManagedTags(id, Actor(c))));
        group.MapPost("/{id:guid}/tags", (HttpContext c, Guid id, TagEdit input) =>
            Results.Ok(Db(c).EditTag(id, Actor(c), input)));
        group.MapGet("/{id:guid}/issue-agents",(HttpContext c,Guid id,bool? mine)=>
            Results.Ok(Db(c).AgentDirectory(id,Actor(c),mine==true)));
        group.MapPut("/{id:guid}/issue-agents",(HttpContext c,Guid id,AgentUpdate input)=>
            Results.Ok(Db(c).UpdateAgent(id,Actor(c),input)));
        group.MapPost("/{id:guid}/issue-agents",(HttpContext c,Guid id,AgentRegistration input)=>
            Results.Ok(Db(c).RegisterAgent(id,Actor(c),input)));
        routes.MapGet("/{issue:guid}/published-text",(HttpContext c,Guid id,Guid issue)=>
            Results.Ok(Db(c).MemberIssueText(id,Actor(c).Id,issue)));
        routes.MapGet("/{issue:guid}/translations",(HttpContext c,Guid id,Guid issue)=>
            Results.Ok(Db(c).TranslationView(id,issue,Actor(c))));
        routes.MapPost("/{issue:guid}/translations",(HttpContext c,Guid id,Guid issue,TranslationInput input)=>
            Results.Ok(Db(c).TranslationView(id,issue,Actor(c),input)));
        routes.MapDelete("/{issue:guid}/translations/{request:guid}",(HttpContext c,Guid id,Guid issue,Guid request)=>
            Results.Ok(Db(c).TranslationView(id,issue,Actor(c),cancel:request)));
        routes.MapGet("/{issue:guid}/inspections",(HttpContext c,Guid id,Guid issue,int? number)=>
            Results.Ok(Db(c).InspectionView(id,issue,Actor(c),number)));
        routes.MapPost("/{issue:guid}/inspections",(HttpContext c,Guid id,Guid issue,InspectionInput input)=>
            Results.Ok(Db(c).AskInspection(id,issue,Actor(c),input)));
        routes.MapPost("/{issue:guid}/inspections/decisions",(HttpContext c,Guid id,Guid issue,InspectionVote input)=>
            Results.Ok(Db(c).DecideInspection(id,issue,Actor(c),input)));
        routes.MapGet("/{issue:guid}/procedures",(HttpContext c,Guid id,Guid issue)=>
            Results.Ok(Db(c).ProcedureView(id,issue,Actor(c))));
        routes.MapPost("/{issue:guid}/procedures",(HttpContext c,Guid id,Guid issue,ProcedureApproval input)=>
            Results.Ok(Db(c).ApproveProcedure(id,issue,Actor(c),input)));
        routes.MapPost("/{issue:guid}/procedures/{request:guid}/{action}",(HttpContext c,Guid id,Guid issue,Guid request,string action,ProcedureReport input)=>
            Results.Ok(Db(c).AdvanceProcedure(id,issue,Actor(c),request,action,input)));
        routes.MapGet("/{issue:guid}/effort",(HttpContext c,Guid id,Guid issue,DateTimeOffset? from,DateTimeOffset? until,string? type)=>
            Results.Ok(Db(c).EffortView(id,issue,Actor(c),from,until,type)));
        routes.MapPost("/{issue:guid}/effort",(HttpContext c,Guid id,Guid issue,EffortEdit input)=>
            Results.Ok(Db(c).WriteEffort(id,issue,Actor(c),input)));
        routes.MapGet("/{issue:guid}/drills",(HttpContext c,Guid id,Guid issue,int? number)=>
            Results.Ok(Db(c).DrillView(id,issue,Actor(c),number)));
        routes.MapPost("/{issue:guid}/drills",(HttpContext c,Guid id,Guid issue,DrillInput input)=>
            Results.Ok(Db(c).RunDrill(id,issue,Actor(c),input)));
        routes.MapGet("/{issue:guid}/timeline",(HttpContext c,Guid id,Guid issue)=>
            Results.Ok(Db(c).Timeline(id,Actor(c).Id,issue)));
        routes.MapPut("/{issue:guid}/tags", (HttpContext c, Guid id, Guid issue, IssueTagEdit input) =>
            Results.Ok(Db(c).SetIssueTags(id, issue, Actor(c), input)));
        MapRecipes(routes);
        MapDecisionRecords(group);
        MapHandoffs(routes);
        MapWorkContext(routes);
        MapArtifactMap(routes);
        MapTrace(group);
        MapWork(routes);
        group.MapGet("/{id:guid}/assignment-routes",(HttpContext c,Guid id)=>Results.Ok(Db(c).AssignmentRoutes(id,Actor(c))));
        group.MapPut("/{id:guid}/assignment-routes",(HttpContext c,Guid id,RoutingEdit edit)=>
            Results.Ok(Db(c).AssignmentRoutes(id,Actor(c),edit)));
        routes.MapGet("/{issue:guid}/assignment",(HttpContext c,Guid id,Guid issue)=>
            Results.Ok(Db(c).AssignmentStatus(id,issue,Actor(c))));
        routes.MapPost("/{issue:guid}/assignment",(HttpContext c,Guid id,Guid issue,AssignmentApproval confirm)=>
            Results.Ok(Db(c).AssignmentStatus(id,issue,Actor(c),confirm)));
        MapCourt(routes);
        routes.MapGet("/{issue:guid}/rechecks",(HttpContext c,Guid id,Guid issue,int? sequence)=>
            Results.Ok(Db(c).ReviewHistory(id,issue,Actor(c),sequence)));
        routes.MapGet("/{issue:guid}/rechecks/{sequence:int}/proof/{index:int}",
            (HttpContext c,Guid id,Guid issue,int sequence,int index,Guid requestId)=>
            {
                c.Response.Headers.CacheControl="private, no-store";
                return Results.Ok(Db(c).ReadCapture(id,issue,Actor(c).Id,sequence,index,requestId));
            });
        routes.MapPost("/{issue:guid}/rechecks",(HttpContext c,Guid id,Guid issue,ReviewCommand input)=>
            Results.Ok(Db(c).ChangeReview(id,issue,Actor(c),input)));
        MapCycle(routes);
        routes.MapPut("/{issue:guid}/governance", (HttpContext c,Guid id,Guid issue,RoleAssignment input) =>
            Results.Ok(Db(c).AssignRoles(id,issue,Actor(c),input)));
        routes.MapGet("/{issue:guid}/governance", (HttpContext c,Guid id,Guid issue) =>
            Results.Ok(Db(c).AssignedRoles(id,issue,Actor(c))));
        routes.MapGet("/updates", (HttpContext c,Guid id,Guid since,bool? summary) =>
            Db(c).WaitForList(id,Actor(c).Id,since,summary==true));
        routes.MapGet("/", (HttpContext c, Guid id, int? page, int? pages) =>
            Results.Ok(Db(c).IssueList(id, Actor(c).Id, page ?? 0, pages ?? 1)));
        routes.MapPost("/{issue:guid}/review-handoff",(HttpContext c,Guid id,Guid issue,ReviewHandoffInput input)=>
            Results.Ok(Db(c).TransferExistingReview(id,Actor(c),issue,input)));
        routes.MapPost("/{issue:guid}/transition", (HttpContext c, Guid id, Guid issue, Transition change) =>
            Results.Ok(Db(c).Move(id, Actor(c), issue, change)));
        group.MapGet("/{id:guid}/notifications/desktop", (HttpContext c, Guid id) =>
            Results.Ok(Db(c).DesktopNotifications(id, Actor(c).Id)));
        group.MapGet("/{id:guid}/notifications", (HttpContext c, Guid id, int? before) =>
            Results.Ok(Db(c).Inbox(id, Actor(c).Id, before)));
        group.MapPost("/{id:guid}/notifications/read", (HttpContext c, Guid id, Receipt input) =>
        {
            if(input.DocumentStamp!=null)Db(c).ReadDocumentNotifications(id,Actor(c).Id,input.DocumentStamp);
            Db(c).ReadThrough(id, Actor(c).Id, input.Through);
            return Results.NoContent();
        });
        routes.MapPost("/", (HttpContext c, Guid id, IssueEdit input) =>
            Results.Ok(Db(c).SaveIssue(id, Actor(c), null, input)));
        routes.MapGet("/{issue:guid}", (HttpContext c, Guid id, Guid issue, bool? withMinutes) =>
            Results.Ok(Db(c).Detail(id, Actor(c).Id, issue, withMinutes == true)));
        routes.MapGet("/{issue:guid}/export/{format}", (HttpContext c, Guid id, Guid issue, string format, int? revision) =>
            Export(c, id, issue, format, revision));
        routes.MapPut("/{issue:guid}", (HttpContext c, Guid id, Guid issue, IssueEdit input) =>
            Results.Ok(Db(c).SaveIssue(id, Actor(c), issue, input)));
        routes.MapPost("/{issue:guid}/progress", (HttpContext c, Guid id, Guid issue, IssueProgress input) =>
            Results.Ok(Db(c).ReportProgress(id,Actor(c),issue,input)));
        routes.MapPost("/{issue:guid}/comments", (HttpContext c, Guid id, Guid issue, NoteInput input) =>
            Results.Ok(new { id = Db(c).Comment(id, Actor(c), issue, input) }));
        routes.MapPost("/{issue:guid}/attachments", (HttpContext c, Guid id, Guid issue, FileInput input) =>
            Results.Ok(new { id = Db(c).Append(id, Actor(c), issue, input.Name, input) }));
    }
}

