{ mo2-mcp: Step - Apply Patch Plan
  Written by mo2-mcp's build_patch. Builds a patch from the newest plan build_patch wrote: the name is in
  "Edit Scripts\mo2-mcp\last.txt", the plan in "Edit Scripts\mo2-mcp\<name>.txt".

  Plan: the first line is "# mo2-mcp patch plan 1|<Patch>.esp"; then one line per record:
    master|ObjectID|winning plugin|EditorID|path;path=Source plugin|...
  For each record the winning plugin's version is copied into the patch, and each listed path is taken back
  from the source plugin's version (the change the winner had undone).

  Run: xEdit through MO2 with all plugins > right-click any plugin > Apply Script > this script.
  The patch is new and ESL flagged. The script does NOT save: check the records, then close xEdit and save.
  Then ask build_patch to verify the saved patch.
  Based on the Step NPC Conflict Patch script (21 Nov 2026).
}
unit UserScript;

function FindFile(n: string): IInterface;
var
  i: integer;
begin
  Result := nil;
  for i := 0 to FileCount - 1 do
    if SameText(GetFileName(FileByIndex(i)), n) then begin
      Result := FileByIndex(i);
      Exit;
    end;
end;

function VersionIn(m: IInterface; fname: string): IInterface;
var
  i: integer;
begin
  Result := nil;
  if SameText(GetFileName(GetFile(m)), fname) then begin
    Result := m;
    Exit;
  end;
  for i := 0 to OverrideCount(m) - 1 do
    if SameText(GetFileName(GetFile(OverrideByIndex(m, i))), fname) then
      Result := OverrideByIndex(m, i);
end;

function CopyPart(src, dst: IInterface; path: string): boolean;
var
  e: IInterface;
  had: boolean;
begin
  had := Assigned(ElementByPath(dst, path));
  if had then
    RemoveElement(dst, path);
  e := ElementByPath(src, path);
  if Assigned(e) then
    wbCopyElementToRecord(e, dst, False, True);
  Result := had or Assigned(e);
end;

function Initialize: integer;
var
  plan, cols, paths, last: TStringList;
  patch, fOwner, m, rW, rS, rP: IInterface;
  i, j, k, p, done, todo, partial: integer;
  planName, patchName, source, header: string;
  ok, whole: boolean;
begin
  Result := 1;
  planName := '';
  last := TStringList.Create;
  if FileExists(ScriptsPath + 'mo2-mcp\last.txt') then begin
    last.LoadFromFile(ScriptsPath + 'mo2-mcp\last.txt');
    if last.Count > 0 then
      planName := Trim(last[0]);
  end;
  last.Free;
  { No input box: xEdit's InputQuery mangles a default read from a file (shown as Chinese-looking text).
    The plan is the newest one build_patch wrote; run build_patch again to point last.txt at another. }
  if planName = '' then begin
    AddMessage('No plan in Edit Scripts\mo2-mcp\last.txt - run build_patch first.');
    Exit;
  end;
  AddMessage('Plan: Edit Scripts\mo2-mcp\' + planName + '.txt');
  if not FileExists(ScriptsPath + 'mo2-mcp\' + planName + '.txt') then begin
    AddMessage('No plan named ' + planName + ' - stopping.');
    Exit;
  end;
  plan := TStringList.Create;
  cols := TStringList.Create;
  paths := TStringList.Create;
  cols.Delimiter := '|';
  cols.StrictDelimiter := True;
  paths.Delimiter := ';';
  paths.StrictDelimiter := True;
  plan.LoadFromFile(ScriptsPath + 'mo2-mcp\' + planName + '.txt');
  header := '# mo2-mcp patch plan 1|';
  ok := (plan.Count > 0) and (Copy(plan[0], 1, Length(header)) = header);
  if not ok then
    AddMessage('Not an mo2-mcp patch plan - stopping.')
  else begin
    patchName := Trim(Copy(plan[0], Length(header) + 1, Length(plan[0])));
    if Assigned(FindFile(patchName)) then begin
      AddMessage(patchName + ' is already loaded - stopping. Disable or delete it first.');
      ok := False;
    end;
  end;
  if ok then begin
    patch := AddNewFileName(patchName, True);
    done := 0;
    todo := 0;
    partial := 0;
    for i := 1 to plan.Count - 1 do begin
      if (Trim(plan[i]) = '') or (Copy(plan[i], 1, 1) = '#') then Continue;
      Inc(todo);
      cols.DelimitedText := plan[i];
      if cols.Count < 5 then begin
        AddMessage('SKIPPED a plan line that is not understood: ' + plan[i]);
        Continue;
      end;
      fOwner := FindFile(cols[0]);
      if not Assigned(fOwner) then begin
        AddMessage('MISSING master ' + cols[0] + ' for ' + cols[3]);
        Continue;
      end;
      m := RecordByFormID(fOwner, (MasterCount(fOwner) shl 24) or StrToInt('$' + cols[1]), False);
      if not Assigned(m) then begin
        AddMessage('MISSING record ' + cols[0] + ':' + cols[1] + ' ' + cols[3]);
        Continue;
      end;
      rW := VersionIn(m, cols[2]);
      if not Assigned(rW) then begin
        AddMessage('MISSING ' + cols[2] + ' version of ' + cols[3]);
        Continue;
      end;
      if not SameText(GetFileName(GetFile(WinningOverride(m))), cols[2]) then
        AddMessage('NOTE: ' + cols[3] + ' is now won by ' + GetFileName(GetFile(WinningOverride(m))) + ', the plan says ' + cols[2]);
      AddRequiredElementMasters(rW, patch, False);
      rP := wbCopyElementToFile(rW, patch, False, True);
      whole := True;
      for j := 4 to cols.Count - 1 do begin
        p := Pos('=', cols[j]);
        source := Copy(cols[j], p + 1, Length(cols[j]));
        rS := VersionIn(m, source);
        if not Assigned(rS) then begin
          AddMessage('MISSING ' + source + ' version of ' + cols[3]);
          whole := False;
          Continue;
        end;
        AddRequiredElementMasters(rS, patch, False);
        paths.DelimitedText := Copy(cols[j], 1, p - 1);
        for k := 0 to paths.Count - 1 do
          if not CopyPart(rS, rP, paths[k]) then
            AddMessage('NOTE: ' + paths[k] + ' found in neither ' + source + ' nor the patch for ' + cols[3]);
      end;
      if whole then
        Inc(done)
      else
        Inc(partial);
    end;
    SortMasters(patch);
    CleanMasters(patch);
    AddMessage(Format('Patched %d of %d records into %s (%d only partly). Nothing is saved yet.', [done, todo, patchName, partial]));
    Result := 0;
  end;
  plan.Free;
  cols.Free;
  paths.Free;
end;

end.
