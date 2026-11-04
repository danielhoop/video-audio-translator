"""Codex CLI adapter. Stdout is exclusively the versioned response envelope."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def executable_command(executable):
    path = shutil.which(executable)
    if path is None:
        raise ValueError(f"Codex executable not found: {executable}. Install Codex CLI and sign in before assessment.")
    path = Path(path)
    if os.name == "nt" and path.suffix.lower() in (".cmd", ".bat", ".ps1"):
        # npm's shim would introduce an extra shell/escaping layer on Windows.
        script = path.parent / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
        node = shutil.which("node")
        if not script.is_file() or node is None:
            raise ValueError("Cannot resolve the npm Codex launcher. Set executable to the native codex.exe path.")
        return [node, str(script)]
    return [str(path)]


def assess(request):
    if request.get("protocol_version") != "1.0":
        raise ValueError("Unsupported assessment protocol version.")
    settings = request["options"]
    command = executable_command(settings["executable"])
    with tempfile.TemporaryDirectory(prefix="translation-assessment-", dir=Path.cwd()) as temporary:
        directory = Path(temporary)
        schema, output = directory / "schema.json", directory / "answer.json"
        schema.write_text(json.dumps(request["response_schema"]), encoding="utf-8")
        command += ["exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
                    "--sandbox", "read-only", "--color", "never", "--model", settings["model"],
                    "-c", "project_doc_max_bytes=0",
                    "-c", "model_reasoning_effort=" + json.dumps(settings["effort"]),
                    "--output-schema", str(schema), "--output-last-message", str(output), "-"]
        # An empty working folder and disabled project-document loading keep
        # repository instructions out of linguistic assessment. CLI auth is reused.
        prompt = request["instructions"] + "\n\n" + json.dumps({
            key: request[key] for key in ("source_language", "target_language", "documentary_context", "batch")
        }, ensure_ascii=False)
        completed = subprocess.run(command, input=prompt, cwd=directory, text=True,
                                   encoding="utf-8", capture_output=True, check=False)
        raw = output.read_text(encoding="utf-8-sig") if output.exists() else ""
        if completed.stderr:
            print(completed.stderr, file=sys.stderr, end="")
        if completed.returncode:
            return {"protocol_version": "1.0", "raw_response": raw,
                    "error": f"Codex exited with code {completed.returncode}: {completed.stderr[-4000:]}"}
        return {"protocol_version": "1.0", "raw_response": raw}


def main():
    try:
        response = assess(json.load(sys.stdin))
    except Exception as error:
        response = {"protocol_version": "1.0", "raw_response": "", "error": str(error)}
    print(json.dumps(response, ensure_ascii=False))


if __name__ == "__main__":
    main()
