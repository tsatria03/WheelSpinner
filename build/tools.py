import subprocess
import os
import sys
import shutil
import json
import configparser

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))

_cfg = configparser.ConfigParser()
_cfg.read(os.path.join(SCRIPT_DIR, "tools.ini"))

_tools = configparser.ConfigParser()
_tools.read(os.path.join(os.path.expanduser("~"), ".game_tools", "tools.ini"))

# This app's tools.ini uses an [app] section (the games use [game]); same keys.
APP          = _cfg["app"]["name"]
PASSWORD     = _cfg["app"]["password"]
NVGT_FILE    = _cfg["app"]["nvgt_file"]
NVGT_OUT     = os.path.splitext(NVGT_FILE)[0]
SRC_DIR      = os.path.join(REPO_DIR, "src")    # the .nvgt source lives here (post-reorg)
ASSETS_DIR   = os.path.join(REPO_DIR, "ws")     # the runtime assets (data, docks, lib, sounds) live here beside the launcher
BUNDLE       = os.path.join(SRC_DIR, NVGT_OUT)  # nvgt -c (run from src) produces this bundle folder
VERSION_NVGT = os.path.join(SRC_DIR, "includes", "version.nvgt")  # generated mirror of version.txt (the source of truth)
# WheelSpinner ships its assets loose (no encrypted sound packs): the whole of each of these folders goes into
# the release as-is. data holds saves and language files; lib holds the runtime DLLs and merges with what nvgt -c placed there.
ASSET_FOLDERS = ["data", "docks", "lib", "sounds"]

SITE_HTML    = _cfg["site"]["html"]
SITE_REPO    = _cfg["site"]["repo"]
SITE_PATH    = _cfg["site"]["path"]

NVGT    = _tools["tools"]["nvgt"]  # shared across all the legacy-engine projects; set in ~/.game_tools/tools.ini
SEVENZIP = _tools["tools"]["sevenzip"]
GH      = _tools["tools"]["gh"]
# No iscc here: this app ships no installer, only the portable 7z.

# The 7z portable copy in releases/archives.
WIN_SOURCE   = os.path.join(REPO_DIR, "releases", "windows", f"{APP}_windows_portable_password_is_{PASSWORD}", NVGT_OUT)
ARCHIVE_DIR  = os.path.join(REPO_DIR, "releases", "archives")
ARCHIVE_NAME = f"{APP}_windows_portable_password_is_{PASSWORD}.7z"
ARCHIVE      = os.path.join(ARCHIVE_DIR, ARCHIVE_NAME)
RELEASE_DIR  = os.path.join(REPO_DIR, "releases", "windows", f"{APP}_windows_portable_password_is_{PASSWORD}")

SKIP = 0
DO = 1
SILENT_SKIP = 2

def ask(prompt, enter_yes=False):
    # With enter_yes, a bare Enter counts as Y, and the prompt says so in words, since a screen reader doesn't voice capitals.
    answer = input(f"{prompt} {'(Y/N, Enter for yes)' if enter_yes else '(Y/N)'}: ").strip().upper()
    return answer == "Y" or (enter_yes and answer == "")

def run(args, capture=False):
    return subprocess.run(args, cwd=REPO_DIR, capture_output=capture, text=True)

def run_out(args):
    return run(args, capture=True).stdout.strip()

def run_cmd(args, cwd=None):
    return subprocess.run(args, cwd=cwd).returncode == 0

def clip(text):
    subprocess.run("clip", input=text.strip(), text=True)

def get_version():
    with open(os.path.join(SCRIPT_DIR, "version.txt"), "r") as f:
        return f.read().strip()

def sync_version_file(version):
    # Mirror version.txt into version.nvgt so the compiled build carries the right version;
    # a compiled release has no build/version.txt beside it to read at runtime. CRLF like the repo.
    with open(VERSION_NVGT, "w", newline="", encoding="utf-8") as f:
        f.write(f'string version = "{version}";\r\n')
    print(f"Synced version {version} into version.nvgt.\n")

# ── Commit ────────────────────────────────────────────────────────────────────

def unpushed_count():
    out = run_out(["git", "log", "origin/HEAD..HEAD", "--oneline"])
    return len([l for l in out.splitlines() if l.strip()])

def do_commit():
    status = run_out(["git", "status", "--short"])
    changes = len([l for l in status.splitlines() if l.strip()])
    print(f"Changes: {changes}")
    print()
    if changes == 0:
        print("No changes to commit.")
        return
    print(status)
    print()
    if not ask("Do you want to commit?"):
        print("Cancelled.")
        return
    # The summary, confirmed on its own, Enter meaning yes: a blank one or No cancels.
    print()
    summary = input("Commit summary: ").strip()
    if not summary:
        print("Summary cannot be empty. Cancelled.")
        return
    print()
    print(f"Summary: {summary}")
    if not ask("Is this correct?", enter_yes=True):
        print("Cancelled.")
        return
    # Then the description, confirmed on its own too, "none" when left blank: No cancels.
    print()
    print("Commit description (enter lines one by one, blank line to finish):")
    desc_lines = []
    while True:
        line = input(f"Line {len(desc_lines) + 1}: ")
        if not line.strip():
            break
        desc_lines.append(line)
    description = "\n".join(desc_lines)
    print()
    print(f"Description: {description if description else 'none'}")
    if not ask("Is this correct?"):
        print("Cancelled.")
        return
    print()
    run(["git", "add", "-A"])
    args = ["git", "commit", "-m", summary]
    if description:
        args += ["-m", description]
    result = run(args)
    if result.returncode != 0:
        print("ERROR: Commit failed.")
        return
    print()
    print(f"Committed {changes} file(s).")
    print()
    if not ask("Do you want to push?"):
        print("Changes committed but not pushed.")
        return
    print()
    result = run(["git", "push"])
    if result.returncode != 0:
        print("ERROR: Push failed.")
    else:
        print("Push complete.")

def do_undo(unpushed):
    if unpushed == 0:
        print("Nothing to undo. All commits have been pushed.")
        return
    last_msg = run_out(["git", "log", "-1", "--format=%s"])
    print(f"Last commit: {last_msg}")
    print()
    if not ask("Undo this commit? Your changes will remain staged."):
        print("Cancelled.")
        return
    result = run(["git", "reset", "--soft", "HEAD~1"])
    if result.returncode != 0:
        print("ERROR: Undo failed.")
    else:
        print("Commit undone. Your changes are still staged.")

def do_push(unpushed):
    if unpushed == 0:
        print("Nothing to push. All commits are already on the remote.")
        return
    log = run_out(["git", "log", "origin/HEAD..HEAD", "--oneline"])
    print(f"Unpushed commits ({unpushed}):")
    print()
    print(log)
    print()
    if not ask("Push these commits to the remote?"):
        print("Cancelled.")
        return
    result = run(["git", "push"])
    if result.returncode != 0:
        print("ERROR: Push failed.")
    else:
        print("Push complete.")

def do_history():
    raw = run_out(["git", "log", "-50", "--decorate-refs=refs/tags", "--format=%h~%ar~%s%d"])
    commits = []
    print()
    print("Last 50 commits:")
    print()
    for i, line in enumerate(raw.splitlines(), 1):
        parts = line.split("~", 2)
        if len(parts) < 3:
            continue
        sha, date, msg = parts
        commits.append((sha, msg))
        print(f"  {i}. {sha}  {msg}  (Time: {date})")
    print()
    pick = input("Select a commit number (or 0 to go back): ").strip()
    if pick == "0" or pick == "":
        return
    try:
        index = int(pick) - 1
        if index < 0 or index >= len(commits):
            raise ValueError
    except ValueError:
        print("Invalid selection.")
        return
    sha, msg = commits[index]
    print()
    print(f"Selected: {sha} {msg}")
    commit_menu(sha, msg)

def commit_menu(sha, msg):
    while True:
        print()
        print("========================")
        print(" Commit Options")
        print("========================")
        print(" 1. Show description")
        print(" 2. Copy SHA")
        print(" 3. Create tag")
        print(" 4. Copy tag")
        print(" 5. Reset to this commit")
        print(" 6. Go back")
        print("========================")
        choice = input("Choose an option: ").strip()
        print()
        if choice == "1":
            show_desc(sha)
        elif choice == "2":
            copy_sha(sha)
        elif choice == "3":
            create_tag(sha)
        elif choice == "4":
            copy_tag(sha)
        elif choice == "5":
            if do_reset(sha):
                return
        elif choice == "6":
            do_history()
            return
        else:
            print("Invalid choice.")

def show_desc(sha):
    desc = run_out(["git", "log", "-1", "--format=%B", sha])
    print(desc if desc else "(No description)")
    print()

def copy_sha(sha):
    full = run_out(["git", "rev-parse", sha])
    clip(full)
    print(f"SHA copied to clipboard: {full}")

def create_tag(sha):
    tag_name = input("Enter tag name: ").strip()
    if not tag_name:
        print("Tag name cannot be empty.")
        return
    result = run(["git", "tag", tag_name, sha])
    if result.returncode != 0:
        print("ERROR: Failed to create tag.")
        return
    print(f'Tag "{tag_name}" created.')
    if ask("Push tag to remote?"):
        run(["git", "push", "origin", tag_name])
        print("Tag pushed.")

def copy_tag(sha):
    tag = run_out(["git", "tag", "--points-at", sha])
    if not tag:
        print("No tag found on this commit.")
    else:
        clip(tag)
        print(f"Tag copied to clipboard: {tag}")

def do_create_tag():
    raw = input("Commit to tag (press Enter for HEAD): ").strip()
    target = raw if raw else "HEAD"
    sha = run_out(["git", "rev-parse", "--verify", target])
    if not sha:
        print(f"ERROR: Could not resolve commit '{target}'.")
        return
    short = sha[:7]
    msg = run_out(["git", "log", "--format=%s", "-1", sha])
    print(f"{target} is at: {short} {msg}")
    if not ask(f"Tag this commit?"):
        print("Cancelled.")
        return
    create_tag(sha)

def do_reset(sha):
    print("WARNING: Resetting will move HEAD to this commit.")
    print()
    print(" 1. Soft (keeps changes staged)")
    print(" 2. Hard (discards all changes permanently)")
    print(" 3. Cancel")
    print()
    choice = input("Choose reset type: ").strip()
    if choice == "3" or choice == "":
        print("Cancelled.")
        return False
    if choice == "1":
        flag = "--soft"
    elif choice == "2":
        flag = "--hard"
        print()
        print("WARNING: Hard reset will permanently discard all uncommitted changes.")
    else:
        print("Invalid choice.")
        return False
    print()
    if not ask(f"Reset to {sha}?"):
        print("Cancelled.")
        return False
    result = run(["git", "reset", flag, sha])
    if result.returncode != 0:
        print("ERROR: Reset failed.")
        return False
    print("Reset complete.")
    return True

# ── Release ───────────────────────────────────────────────────────────────────

def do_website_update(version, tag, skip_website):
    do_website = False
    if skip_website == DO:
        do_website = True
    elif skip_website == SKIP:
        do_website = ask("Do you want to update the app's website?")

    if not do_website:
        if skip_website == SKIP:
            print("Skipping website update.\n")
        return

    print("Updating website...")
    ps1 = os.path.join(SCRIPT_DIR, "site_updater.ps1")
    if not run_cmd(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1, "-HtmlFile", SITE_HTML, "-Version", version, "-Tag", tag]):
        print("ERROR: Failed to update website HTML.")
        return
    print("Website updated.\n")

    version_txt = os.path.join(os.path.dirname(SITE_HTML), "version.txt")
    version_txt_relpath = os.path.dirname(SITE_PATH).replace("\\", "/") + "/version.txt"
    version_txt_updated = False
    if os.path.exists(version_txt):
        with open(version_txt, "w", encoding="utf-8") as f:
            f.write(version)
        print(f"Updated {version_txt} to {version}.\n")
        version_txt_updated = True

    print("Committing website changes...")
    log = subprocess.run(["git", "log", "--oneline"], cwd=SITE_REPO, capture_output=True, text=True).stdout
    if f"Updated {APP} to version {version}." in log:
        print("WARNING: Commit already exists. Skipping commit.\n")
        return

    add_targets = [SITE_PATH]
    if version_txt_updated:
        add_targets.append(version_txt_relpath)
    run_cmd(["git", "add"] + add_targets, cwd=SITE_REPO)
    # Nothing staged means the page already showed this version (say, committed by hand), and git commit would fail
    # with nothing to commit; the check above only catches an earlier commit with this exact message.
    if run_cmd(["git", "diff", "--cached", "--quiet", "--"] + add_targets, cwd=SITE_REPO):
        print("Website already up to date. Nothing to commit.\n")
        return
    if not run_cmd(["git", "commit", "-m", f"Updated {APP} to version {version}."], cwd=SITE_REPO):
        print("ERROR: Failed to commit website changes.")
        return
    if not run_cmd(["git", "push"], cwd=SITE_REPO):
        print("ERROR: Failed to push website changes.")
        return
    print("Website committed and pushed.\n")

def run_release(skip_compile, skip_package, skip_release, skip_website, skip_empty_release, interactive=True):
    version = get_version()
    if not version:
        print("ERROR: Could not read version from version.txt.")
        return

    title = f"{APP} V{version}"
    tag = f"V{version}0"

    print(f"\nVersion: {version}")
    print(f"Tag:     {tag}")
    print(f"Title:   {title}\n")

    if skip_release != SILENT_SKIP:
        head_sha = run_out(["git", "rev-parse", "--verify", "HEAD"])
        existing_tag_sha = run_out(["git", "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}"])
        existing_release = subprocess.run([GH, "release", "view", tag], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=REPO_DIR).returncode == 0
        if existing_tag_sha or existing_release:
            print(f"WARNING: {tag} already exists.")
            if existing_tag_sha:
                short = existing_tag_sha[:7]
                msg = run_out(["git", "log", "--format=%s", "-1", existing_tag_sha])
                if existing_tag_sha != head_sha:
                    head_short = head_sha[:7] if head_sha else "?"
                    head_msg = run_out(["git", "log", "--format=%s", "-1", "HEAD"])
                    print(f"  Tag points to {short} {msg}")
                    print(f"  This release will MOVE the tag to HEAD ({head_short} {head_msg}).")
                else:
                    print(f"  Tag already points to HEAD, so it will not move.")
            if existing_release:
                kind = release_kind(tag)
                if kind:
                    print(f"  GitHub release {tag} is a {kind.upper()}, and will be deleted and recreated with new assets.")
                else:
                    print(f"  GitHub release {tag} will be deleted and recreated with new assets.")
            print()
            if interactive:
                if not ask("Continue with the release?"):
                    print("Release cancelled.")
                    return
            else:
                print("ERROR: Refusing to overwrite an existing tag or release in non-interactive mode.")
                print("       Delete the tag and release manually first, or run tools.py interactively.")
                return

    # Compile
    do_compile = False
    if skip_compile == DO:
        do_compile = True
    elif skip_compile == SKIP:
        do_compile = ask("Do you want to compile this project?")

    if do_compile:
        print("Compiling NVGT source...")
        sync_version_file(version)
        # The source lives in src/; run nvgt -c from there so the bundle lands in src/<name>.
        if not run_cmd([NVGT, "-c", "-Q", NVGT_FILE], cwd=SRC_DIR):
            print("ERROR: NVGT compilation failed.")
            return
        print("Compilation successful.\n")
        print("Copying assets into the compiled bundle...")
        # The assets live in ws/; copy them into the bundle so they sit cwd-relative beside the exe. There are no
        # encrypted packs: each asset folder (data, docks, lib, sounds) is copied whole, exactly as it ships loose.
        for folder in ASSET_FOLDERS:
            asset_src = os.path.join(ASSETS_DIR, folder)
            if not os.path.isdir(asset_src):
                print(f"ERROR: missing asset folder: {asset_src}")
                return
            shutil.copytree(asset_src, os.path.join(BUNDLE, folder), dirs_exist_ok=True)
        print("Copied data, docks, lib and sounds into the bundle.")
        print("Replacing compiled output in release folder...")
        cst_dest = os.path.join(RELEASE_DIR, NVGT_OUT)
        if os.path.exists(cst_dest):
            shutil.rmtree(cst_dest)
        os.makedirs(os.path.dirname(cst_dest), exist_ok=True)
        shutil.move(BUNDLE, cst_dest)
        print("Release folder updated.\n")
    elif skip_compile == SKIP:
        print("Skipping compilation.\n")

    # Package
    do_package = False
    if skip_package == DO:
        do_package = True
    elif skip_package == SKIP:
        do_package = ask("Do you want to package this project?")

    if do_package:
        if not os.path.exists(WIN_SOURCE):
            print("ERROR: compiled app folder not found in release directory. Please compile the full project first.")
            return
        print("Building Windows portable 7z archive...")
        if os.path.exists(ARCHIVE):
            os.remove(ARCHIVE)
        os.makedirs(ARCHIVE_DIR, exist_ok=True)
        if not run_cmd([SEVENZIP, "a", "-t7z", ARCHIVE, WIN_SOURCE, "-mx=9", "-m0=LZMA2", "-md=64m", "-mfb=64", "-ms=on", "-mmt=12", f"-p{PASSWORD}", "-mhe=on"]):
            print("ERROR: 7z archive build failed.")
            return
        print("Archive built successfully.\n")
    elif skip_package == SKIP:
        print("Skipping packaging.\n")

    # Release
    do_rel = False
    if skip_release == DO:
        do_rel = True
    elif skip_release == SKIP:
        do_rel = ask("Do you want to release this project?")

    if not do_rel:
        if skip_release == SKIP:
            print("Skipping release.\n")
        do_website_update(version, tag, skip_website)
        return

    assets = []
    if os.path.exists(ARCHIVE):
        assets.append(ARCHIVE)

    if not assets:
        print("WARNING: No assets found.\n")
        proceed = False
        if skip_empty_release == DO:
            proceed = True
        elif skip_empty_release == SKIP:
            proceed = ask("Do you still want to create an empty release?")
        if not proceed:
            print("Release cancelled.\n")
            return

    # A draft is private: only people with write access see it, and its files can't be downloaded until it's published.
    # A pre-release is labeled not final and never marked latest; on its own it's public, so anyone with the link can
    # download it, and as a draft too it stays hidden until published, then comes out as a public pre-release.
    draft = interactive and ask("Do you want to make this a draft?")
    prerelease = interactive and ask("Do you want to make this a pre-release?")
    print()

    print(f"Tagging latest commit as {tag}...")
    run_cmd(["git", "tag", "-f", tag], cwd=REPO_DIR)
    run_cmd(["git", "push", "origin", "-f", tag], cwd=REPO_DIR)

    print("\nDeleting existing release if it exists...")
    subprocess.run([GH, "release", "delete", tag, "--yes"], cwd=REPO_DIR, stderr=subprocess.DEVNULL)

    kind = release_kind_name(draft, prerelease)
    print(f"\nCreating GitHub {kind or 'release'} {title} with tag {tag}...\n")
    cmd = [GH, "release", "create", tag] + assets + ["--title", title, "--notes", ""]
    if draft:
        cmd.append("--draft")
    if prerelease:
        cmd.append("--prerelease")
    if not run_cmd(cmd, cwd=REPO_DIR):
        print("ERROR: GitHub release creation failed.")
        return

    if draft or prerelease:
        # The website tells the app's updater about a new version: never for a draft, whose files can't be downloaded
        # yet, nor a pre-release, which is only for the people you send it to.
        print(f"\n{kind[0].upper() + kind[1:]} created. Publish it with 'Publish a draft or pre-release' when you're ready.")
        print(f"Skipping website update for a {kind}.\n")
        return

    print("\nRelease complete.\n")

    if not assets:
        print("WARNING: No assets were released. Skipping website update.\n")
        return

    do_website_update(version, tag, skip_website)

def release_kind_name(draft, prerelease):
    # "pre-release draft", "draft", "pre-release", or "" for a normal release.
    if draft and prerelease:
        return "pre-release draft"
    if draft:
        return "draft"
    if prerelease:
        return "pre-release"
    return ""

def release_kind(tag):
    out = subprocess.run([GH, "release", "view", tag, "--json", "isDraft,isPrerelease"], cwd=REPO_DIR, capture_output=True, text=True).stdout
    try:
        info = json.loads(out or "{}")
    except ValueError:
        return ""
    return release_kind_name(info.get("isDraft"), info.get("isPrerelease"))

def tag_version(tag):
    # V3.30 -> 3.3, the version.txt form the website and title use.
    return tag[1:-1] if tag.startswith("V") and tag.endswith("0") and len(tag) > 2 else tag.lstrip("V")

def version_key(version):
    try:
        return tuple(int(p) for p in version.split("."))
    except ValueError:
        return (0,)

def do_publish_draft():
    # Publishing keeps the files: a draft or a public pre-release becomes a normal release, and a pre-release draft
    # becomes a public pre-release, to be published again later as a normal one.
    result = subprocess.run([GH, "release", "list", "--limit", "100", "--json", "tagName,name,isDraft,isPrerelease"], cwd=REPO_DIR, capture_output=True, text=True)
    if result.returncode != 0:
        print("ERROR: Could not list the GitHub releases.")
        return
    releases = json.loads(result.stdout or "[]")
    drafts = [r for r in releases if r.get("isDraft") or r.get("isPrerelease")]
    if not drafts:
        print("There are no drafts or pre-releases.")
        return
    drafts.sort(key=lambda r: version_key(tag_version(r["tagName"])))
    print("Drafts and pre-releases:")
    print()
    for i, r in enumerate(drafts, 1):
        print(f" {i}. {r['name'] or r['tagName']} ({r['tagName']}, {release_kind_name(r.get('isDraft'), r.get('isPrerelease'))})")
    print(f" {len(drafts) + 1}. Cancel")
    print()
    choice = input("Choose one to publish: ").strip()
    if not choice.isdigit() or not 1 <= int(choice) <= len(drafts):
        print("Cancelled.")
        return
    picked = drafts[int(choice) - 1]
    tag = picked["tagName"]
    version = tag_version(tag)
    name = picked["name"] or tag
    to_prerelease = picked.get("isDraft") and picked.get("isPrerelease")
    print()
    if not ask(f"Publish {name} to everyone as a {'pre-release' if to_prerelease else 'normal release'}?"):
        print("Cancelled.")
        return
    print()
    if to_prerelease:
        if not run_cmd([GH, "release", "edit", tag, "--draft=false"], cwd=REPO_DIR):
            print("ERROR: Publishing the release failed.")
            return
        print(f"\nPublished {name} as a pre-release. Skipping website update for a pre-release.\n")
        return
    # An older version published after a newer one isn't marked latest, so GitHub's latest stays the newest.
    newest = max((version_key(tag_version(r["tagName"])) for r in releases if not r.get("isDraft") and not r.get("isPrerelease")), default=(0,))
    cmd = [GH, "release", "edit", tag, "--draft=false", "--prerelease=false"]
    if version_key(version) < newest:
        cmd.append("--latest=false")
    if not run_cmd(cmd, cwd=REPO_DIR):
        print("ERROR: Publishing the release failed.")
        return
    print(f"\nPublished {name}.\n")
    do_website_update(version, tag, SKIP)

# ── Cleanup ───────────────────────────────────────────────────────────────────

def do_delete_packages():
    # The portable 7z in releases/archives, which the package stage rebuilds.
    found = [p for p in (ARCHIVE,) if os.path.exists(p)]
    if not found:
        print("There are no packages to delete.")
        return
    print("These packages will be deleted:")
    for p in found:
        print(f"  {os.path.basename(p)}")
    print()
    if not ask("Delete them?"):
        print("Cancelled.")
        return
    for p in found:
        try:
            os.remove(p)
            print(f"Deleted {os.path.basename(p)}.")
        except OSError as e:
            print(f"ERROR: Could not delete {os.path.basename(p)}: {e}")

def do_delete_compiled():
    # The compiled app itself, the ws folder nvgt -c makes, inside releases/windows; the compile stage rebuilds it.
    if not os.path.exists(WIN_SOURCE):
        print("There is no compiled app to delete.")
        return
    print(f"This compiled app folder will be deleted:\n  {os.path.relpath(WIN_SOURCE, REPO_DIR)}\n")
    if not ask("Delete it?"):
        print("Cancelled.")
        return
    try:
        shutil.rmtree(WIN_SOURCE)
        print(f"Deleted {NVGT_OUT}.")
    except OSError as e:
        print(f"ERROR: Could not delete the compiled app: {e}")

def do_delete_all_builds():
    # Both the package and the compiled app, listed together, then one question.
    found = [p for p in (ARCHIVE, WIN_SOURCE) if os.path.exists(p)]
    if not found:
        print("There is nothing to delete.")
        return
    print("These will be deleted:")
    for p in found:
        print(f"  {os.path.basename(p)}")
    print()
    if not ask("Delete them all?"):
        print("Cancelled.")
        return
    for p in found:
        try:
            if os.path.isdir(p):
                shutil.rmtree(p)
            else:
                os.remove(p)
            print(f"Deleted {os.path.basename(p)}.")
        except OSError as e:
            print(f"ERROR: Could not delete {os.path.basename(p)}: {e}")

# ── Main menu ─────────────────────────────────────────────────────────────────

def menu():
    while True:
        unpushed = unpushed_count()
        print()
        print("========================")
        print(f"  {APP} Tools")
        print("========================")
        print(" --- Commit ---")
        print(" 1. Make a commit")
        print(f" 2. Undo last commit (unpushed: {unpushed})")
        print(f" 3. Push commits (unpushed: {unpushed})")
        print(" 4. Show commit history")
        print(" 5. Create tag manually")
        print(" --- Release ---")
        print(" 6. Full release")
        print(" 7. Compile only")
        print(" 8. Package only")
        print(" 9. Compile and package only")
        print(" 10. Release only")
        print(" 11. Website only")
        print(" 12. Publish a draft or pre-release")
        print(" --- Cleanup ---")
        print(" 13. Delete package")
        print(" 14. Delete compiled app")
        print(" 15. Delete package and compiled app")
        print(" ---")
        print(" 16. Exit")
        print("========================")
        choice = input("Choose an option: ").strip()
        print()
        if choice == "1":
            do_commit()
        elif choice == "2":
            do_undo(unpushed)
        elif choice == "3":
            do_push(unpushed)
        elif choice == "4":
            do_history()
        elif choice == "5":
            do_create_tag()
        elif choice == "6":
            run_release(SKIP, SKIP, SKIP, SKIP, SKIP)
        elif choice == "7":
            run_release(DO, SILENT_SKIP, SILENT_SKIP, SILENT_SKIP, SILENT_SKIP)
        elif choice == "8":
            run_release(SILENT_SKIP, DO, SILENT_SKIP, SILENT_SKIP, SILENT_SKIP)
        elif choice == "9":
            run_release(DO, DO, SILENT_SKIP, SILENT_SKIP, SILENT_SKIP)
        elif choice == "10":
            run_release(SILENT_SKIP, SILENT_SKIP, DO, SILENT_SKIP, DO)
        elif choice == "11":
            run_release(SILENT_SKIP, SILENT_SKIP, SILENT_SKIP, DO, SILENT_SKIP)
        elif choice == "12":
            do_publish_draft()
        elif choice == "13":
            do_delete_packages()
        elif choice == "14":
            do_delete_compiled()
        elif choice == "15":
            do_delete_all_builds()
        elif choice == "16":
            sys.exit(0)
        else:
            print("Invalid choice. Please enter 1-16.")

if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        menu()
    else:
        usage = (
            "Usage: tools.py <skip_compile> <skip_package> <skip_release> "
            "<skip_website> <skip_empty_release>\n"
            f"  Each flag must be {SKIP} (ask), {DO} (force run), or {SILENT_SKIP} (skip silently)."
        )
        if len(args) != 5:
            print(f"Error: expected 5 args, got {len(args)}.\n{usage}")
            sys.exit(2)
        try:
            flags = [int(a) for a in args]
        except ValueError:
            print(f"Error: all args must be integers.\n{usage}")
            sys.exit(2)
        if any(f not in (SKIP, DO, SILENT_SKIP) for f in flags):
            print(f"Error: each flag must be {SKIP}, {DO}, or {SILENT_SKIP}.\n{usage}")
            sys.exit(2)
        run_release(*flags, interactive=False)
