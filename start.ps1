# Opens unhand on Windows. The first run installs uv (https://docs.astral.sh/uv) if it is missing,
# and uv brings Python and the packages into its own folder. Nothing else has to be installed.
$ErrorActionPreference = "Stop"
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) {
    $env:Path = "$HOME\.local\bin;$env:Path"
}
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) {
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
}
uvx --python 3.12 --from "unhand[pdf] @ https://github.com/smhndz/unhand/archive/refs/heads/main.zip" unhand @args
