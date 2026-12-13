<#
.SYNOPSIS
    Installs all skills from this repository into Antigravity's global skills folder (~/.gemini/config/skills)
    or into a target project's .agents/skills folder.
.EXAMPLE
    .\install.ps1
    .\install.ps1 -ProjectPath "C:\path\to\my-project"
#>
param(
    [string]$ProjectPath = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$SkillsSources = @((Join-Path $RepoRoot "skills"), (Join-Path $RepoRoot "plugins\ideation\skills"))

if ($ProjectPath -ne "") {
    $TargetDir = Join-Path $ProjectPath ".agents\skills"
} else {
    $TargetDir = Join-Path $env:USERPROFILE ".gemini\config\skills"
}

New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null

$SkillFolders = $SkillsSources | ForEach-Object { Get-ChildItem -Path $_ -Directory }
foreach ($Skill in $SkillFolders) {
    $Dest = Join-Path $TargetDir $Skill.Name
    Copy-Item -Recurse -Force $Skill.FullName $Dest
    Write-Host "[OK] Installed skill '$($Skill.Name)' -> $Dest"
}

Write-Host "`nDone! All $($SkillFolders.Count) skills installed cleanly."
