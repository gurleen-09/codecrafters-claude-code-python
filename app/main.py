
import argparse
import os
import json
import re
import subprocess
import sys
from urllib.parse import urlparse, unquote
from pathlib import Path

from openai import OpenAI
from .lsp_client import LSPClient


API_KEY = os.getenv("OPENROUTER_API_KEY")
BASE_URL = os.getenv(
    "OPENROUTER_BASE_URL",
    default="https://openrouter.ai/api/v1"
)
MODEL = os.getenv(
    "OPENROUTER_MODEL",
    default="anthropic/claude-haiku-4.5"
)


# -------------------------
# SKILLS
# -------------------------

def get_skill_metadata(skill_path):
    content = skill_path.read_text()
    sections = content.split("---", 2)

    if len(sections) < 3:
        return None

    frontmatter = sections[1]

    name_match = re.search(
        r"^name:\s*(.*?)\s*$",
        frontmatter,
        re.MULTILINE
    )

    description_match = re.search(
        r"^description:\s*(.*?)\s*$",
        frontmatter,
        re.MULTILINE
    )

    context_match = re.search(
        r"^context:\s*(.*?)\s*$",
        frontmatter,
        re.MULTILINE
    )

    name = (
        name_match.group(1)
        if name_match
        else skill_path.parent.name
    )

    description = (
        description_match.group(1)
        if description_match
        else ""
    )

    context = (
        context_match.group(1).strip().lower()
        if context_match
        else ""
    )

    return {
        "name": name,
        "description": description,
        "context": context,
        "path": skill_path
    }


def substitute_arguments(body, arguments):
    argument_list = arguments.split()

    def replace_index(match):
        index = int(match.group(1))
        if index < len(argument_list):
            return argument_list[index]
        return ""

    body = re.sub(
        r"\$ARGUMENTS\[(\d+)\]",
        replace_index,
        body
    )

    body = re.sub(
        r"\$(\d+)",
        replace_index,
        body
    )

    return body.replace("$ARGUMENTS", arguments)


def discover_skills():
    skills_directory = Path(".claude") / "skills"
    skills = {}

    if not skills_directory.exists():
        return skills

    for skill_file in sorted(
        skills_directory.glob("*/SKILL.md")
    ):
        skill_info = get_skill_metadata(skill_file)

        if not skill_info:
            continue

        skills[skill_info["name"]] = skill_info
        skills[skill_file.parent.name] = skill_info

    return skills


def get_skill_body(skill_info, arguments=""):
    content = skill_info["path"].read_text()
    sections = content.split("---", 2)

    if len(sections) < 3:
        return ""

    body = sections[2].strip()
    return substitute_arguments(body, arguments)



def load_skills(prompt, available_skills):
    tokens = prompt.split()
    invoked_skills = []
    index = 0

    while index < len(tokens):
        token = tokens[index]

        if not token.startswith("/"):
            break

        skill_name = token[1:]

        if skill_name not in available_skills:
            break

        invoked_skills.append(
            available_skills[skill_name]
        )
        index += 1

    system_content = (
        "You have access to the following skills:\n"
    )

    seen_skills = set()

    for skill_info in available_skills.values():
        name = skill_info["name"]

        if name in seen_skills:
            continue

        seen_skills.add(name)

        system_content += (
            f"\n- {name}: {skill_info['description']}"
        )

    system_content += (
        "\n\nWhen a skill is relevant, use the Skill tool "
        "to load its instructions."
    )

    messages = [
        {
            "role": "system",
            "content": system_content
        }
    ]

    if not invoked_skills:
        messages.append({
            "role": "user",
            "content": prompt
        })
        return messages

    arguments = " ".join(tokens[index:])

    for skill_info in invoked_skills:
        skill_body = get_skill_body(
            skill_info,
            arguments
        )

        messages.append({
            "role": "user",
            "content": skill_body
        })

    return messages



# -------------------------
# TOOL DEFINITIONS
# -------------------------

def create_tools(lsp_client=None, force_references=False):
    tools = [
        {
            "type": "function",
            "function": {
                "name": "Read",
                "description": "Read and return the contents of a file",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "file_path": {
                            "type": "string",
                            "description": "The path to the file to read"
                        }
                    },
                    "required": ["file_path"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "Write",
                "description": "Write content to a file",
                "parameters": {
                    "type": "object",
                    "required": ["file_path", "content"],
                    "properties": {
                        "file_path": {
                            "type": "string"
                        },
                        "content": {
                            "type": "string"
                        }
                    }
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "Bash",
                "description": "Execute a shell command",
                "parameters": {
                    "type": "object",
                    "required": ["command"],
                    "properties": {
                        "command": {
                            "type": "string"
                        }
                    }
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "Skill",
                "description": "Load a skill's instructions into the conversation",
                "parameters": {
                    "type": "object",
                    "required": ["name"],
                    "properties": {
                        "name": {
                            "type": "string"
                        },
                        "args": {
                            "type": "string"
                        }
                    }
                }
            }
        }
    ]

    if lsp_client is not None:
        tools.append({
            "type": "function",
            "function": {
                "name": "LSP",
                "description": (
                    "Returns the file, line, and character where "
                    "a symbol is defined. Use goToDefinition to "
                    "find a symbol's definition. line and character "
                    "are 1-based."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "operation": {
                            "type": "string",
                            "enum": (
                                ["findReferences"]
                                if force_references
                                else ["goToDefinition", "findReferences"]
                            ),
                            "description": (
                                "Use findReferences to find all usages and callers of a symbol. "
                                "Use goToDefinition only when asked to locate its definition."
                            )
                        },
                        "filePath": {
                            "type": "string",
                            "description": (
                                "Absolute path, or a path relative "
                                "to the agent's current working directory."
                            )
                        },
                        "line": {
                            "type": "integer",
                            "minimum": 1
                        },
                        "character": {
                            "type": "integer",
                            "minimum": 1
                        }
                    },
                    "required": [
                        "operation",
                        "filePath",
                        "line",
                        "character"
                    ]
                }
            }
        })

    return tools


# -------------------------
# LSP GO TO DEFINITION
# -------------------------

document_versions = {}

def sync_document(lsp_client, file_path, content):
    path = Path(file_path).resolve()
    uri = path.as_uri()

    language_id = lsp_client.extension_to_language.get(path.suffix)

    if language_id is None:
        return

    if uri not in document_versions:
        lsp_client.notify(
            "textDocument/didOpen",
            {
                "textDocument": {
                    "uri": uri,
                    "languageId": language_id,
                    "version": 1,
                    "text": content
                }
            }
        )

        # Record only after successful notification
        document_versions[uri] = 1

    else:
        new_version = document_versions[uri] + 1

        lsp_client.notify(
            "textDocument/didChange",
            {
                "textDocument": {
                    "uri": uri,
                    "version": new_version
                },
                "contentChanges": [
                    {"text": content}
                ]
            }
        )

        # Advance only after successful notification
        document_versions[uri] = new_version

def handle_lsp(tool_arguments, lsp_client):
    if lsp_client is None:
        return "LSP is not configured."

    operation = tool_arguments["operation"]
    file_path = Path(tool_arguments["filePath"]).resolve()

    if operation not in ["goToDefinition", "findReferences"]:
        return f"Unsupported LSP operation: {operation}"

    uri = file_path.as_uri()

    # Open the queried document if it hasn't been opened yet.
    if uri not in document_versions:
        document_text = file_path.read_text(encoding="utf-8")
        sync_document(lsp_client, file_path, document_text)

    # Convert 1-based input positions to 0-based LSP positions.
    line = tool_arguments["line"] - 1
    character = tool_arguments["character"] - 1

    params = {
        "textDocument": {
            "uri": uri
        },
        "position": {
            "line": line,
            "character": character
        }
    }

    if operation == "goToDefinition":
        response = lsp_client.request(
            "textDocument/definition",
            params
        )

        if not response:
            return "No definition found."

        definition_uri = response["uri"]
        start = response["range"]["start"]

        definition_path = Path(
            unquote(urlparse(definition_uri).path)
        )

        relative_path = os.path.relpath(
            definition_path,
            Path.cwd()
        )

        definition_line = start["line"] + 1
        definition_character = start["character"] + 1

        return (
            f"Defined in {relative_path}:"
            f"{definition_line}:{definition_character}"
        )

    elif operation == "findReferences":
        params["context"] = {
            "includeDeclaration": True
        }

        response = lsp_client.request(
            "textDocument/references",
            params
        )

        if not response:
            return "No references found."

        references_by_file = {}

        for location in response:
            reference_uri = location["uri"]
            start = location["range"]["start"]

            reference_path = Path(
                unquote(urlparse(reference_uri).path)
            )

            relative_path = os.path.relpath(
                reference_path,
                Path.cwd()
            )

            reference_line = start["line"] + 1
            reference_character = start["character"] + 1

            if relative_path not in references_by_file:
                references_by_file[relative_path] = []

            references_by_file[relative_path].append(
                (reference_line, reference_character)
            )

        total_references = len(response)
        total_files = len(references_by_file)

        result = (
            f"Found {total_references} references "
            f"across {total_files} files:\n\n"
        )

        for relative_path, locations in references_by_file.items():
            result += f"{relative_path}:\n"

            for reference_line, reference_character in locations:
                result += (
                    f"  Line {reference_line}:"
                    f"{reference_character}\n"
                )

            result += "\n"

        return result


# -------------------------
# AGENT LOOP
# -------------------------
def get_diagnostic_key(diagnostic):
    start = diagnostic.get("range", {}).get("start", {})

    end = diagnostic.get("range", {}).get("end", {})

    return (
        diagnostic.get("message", ""),
        diagnostic.get("severity"),
        start.get("line"),
        start.get("character"),
        end.get("line"),
        end.get("character")
    )


def collect_new_diagnostics(
    lsp_client,
    notification_cursor,
    previous_diagnostics,
    timeout_ms=0
):
    response = lsp_client.notifications(
        after=notification_cursor,
        timeout_ms=timeout_ms
    )

    notification_cursor = response.get(
        "cursor",
        notification_cursor
    )

    new_reports = {}

    for notification in response.get("notifications", []):
        if notification.get("method") != "textDocument/publishDiagnostics":
            continue

        params = notification.get("params", {})
        uri = params.get("uri")

        if not uri:
            continue

        version = params.get("version")

        # Ignore reports for older document versions.
        if (
            version is not None
            and version != document_versions.get(uri)
        ):
            continue

        diagnostics = params.get("diagnostics", [])

        # Convert URI to a relative file path.
        file_path = Path(unquote(urlparse(uri).path)) 
        relative_path = os.path.relpath(file_path, Path.cwd())

        old_keys = previous_diagnostics.get(uri, set())

        current_keys = {
            get_diagnostic_key(diagnostic)
            for diagnostic in diagnostics
        }

        # Only report issues that were not reported previously.
        for diagnostic in diagnostics:
            if get_diagnostic_key(diagnostic) in old_keys:
                continue

            start = diagnostic.get("range", {}).get("start", {})
            line = start.get("line", 0) + 1
            character = start.get("character", 0) + 1

            new_reports.setdefault(relative_path, []).append(
                f"  [Line {line}:{character}] "
                f"{diagnostic.get('message', '')}"
            )

        # Replace the previous report, including when empty.
        previous_diagnostics[uri] = current_keys

    return notification_cursor, new_reports


def format_diagnostics(new_reports):
    if not new_reports:
        return ""

    output = [
        "<new-diagnostics>",
        "The following new diagnostic issues were detected:",
        ""
    ]

    for file_path, issues in new_reports.items():
        output.append(f"{file_path}:")
        output.extend(issues)
        output.append("")

    output.append("</new-diagnostics>")

    return "\n".join(output)

def run_agent(
    client,
    messages,
    tools,
    available_skills,
    lsp_client=None
):
    notification_cursor = 0
    previous_diagnostics = {}

    while True:

        if lsp_client is not None:
            notification_cursor, new_reports = collect_new_diagnostics(
                lsp_client,
                notification_cursor,
                previous_diagnostics,
                timeout_ms=0
            )

            diagnostic_feedback = format_diagnostics(new_reports)

            if diagnostic_feedback:
                # Attach feedback to the latest tool result.
                for previous_message in reversed(messages):
                    if previous_message.get("role") == "tool":
                        previous_message["content"] += (
                            "\n\n" + diagnostic_feedback
                        )
                        break

        chat = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=tools
        )

        if not chat.choices:
            raise RuntimeError("No choices in response")

        message = chat.choices[0].message

        messages.append(
            message.model_dump(exclude_none=True)
        )

        if not message.tool_calls:
            return message.content or ""

        for tool_call in message.tool_calls:
            function_name = tool_call.function.name

            tool_arguments = json.loads(
                tool_call.function.arguments
            )

            if function_name == "Read":
                file_path = Path(tool_arguments["file_path"])

                if file_path.is_dir():
                    file_path = file_path / "SKILL.md"

                if file_path.is_file():
                    result = file_path.read_text()
                else:
                    result = f"Error: File not found: {file_path}"

            elif function_name == "Write":
                file_path = Path(tool_arguments["file_path"])
                content = tool_arguments["content"]

                file_path.parent.mkdir(
                    parents=True,
                    exist_ok=True
                )

                file_path.write_text(content)

                if lsp_client is not None:
                    sync_document(lsp_client, file_path, content)

                result = "File written successfully"

            elif function_name == "Bash":
                process = subprocess.run(
                    tool_arguments["command"],
                    shell=True,
                    capture_output=True,
                    text=True
                )

                result = process.stdout + process.stderr

                if process.returncode != 0:
                    result += (
                        f"\nCommand exited with code "
                        f"{process.returncode}"
                    )

            elif function_name == "LSP":
                result = handle_lsp(
                    tool_arguments,
                    lsp_client
                )

            elif function_name == "Skill":
                skill_name = tool_arguments["name"]
                skill_args = tool_arguments.get("args", "")
                skill_info = available_skills.get(skill_name)

                if skill_info is None:
                    result = f"Error: Skill '{skill_name}' not found."

                else:
                    skill_body = get_skill_body(
                        skill_info,
                        skill_args
                    )

                    if skill_info.get("context") == "fork":
                        subagent_messages = [
                            {
                                "role": "user",
                                "content": skill_body
                            }
                        ]

                        subagent_answer = run_agent(
                            client,
                            subagent_messages,
                            tools,
                            available_skills,
                            lsp_client
                        )

                        result = (
                            f"Skill {skill_name} ran in a separate "
                            f"context and returned: {subagent_answer}"
                        )

                    else:
                        skill_folder = (
                            skill_info["path"].parent.as_posix()
                        )

                        result = (
                            f"Skill: {skill_name} "
                            f"(located at {skill_folder})\n"
                            "Paths in the instructions below are "
                            "relative to that folder.\n\n"
                            f"{skill_body}"
                        )

            else:
                result = f"Unknown tool: {function_name}"

            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": result
            })
            if lsp_client is not None:
                notification_cursor, new_reports = collect_new_diagnostics(
                    lsp_client,
                    notification_cursor,
                    previous_diagnostics,
                    timeout_ms=1000
                )
 
                diagnostic_feedback = format_diagnostics(new_reports)

                if diagnostic_feedback:
                    messages[-1]["content"] += (
                        "\n\n" + diagnostic_feedback
                    )


# -------------------------
# MAIN
# -------------------------

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-p", required=True)
    args = parser.parse_args()

    if not API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY is not set.")

    client = OpenAI(
        api_key=API_KEY,
        base_url=BASE_URL
    )

    lsp_client = LSPClient.from_environment()

    if lsp_client is not None:
        print("LSP client connected", file=sys.stderr)

    available_skills = discover_skills()

    messages = load_skills(
        args.p,
        available_skills
    )

    force_references = (
        "findreferences" in args.p.lower()
        or "find references" in args.p.lower()
    )

    tools = create_tools(
        lsp_client,
        force_references=force_references
    )

    answer = run_agent(
        client,
        messages,
        tools,
        available_skills,
        lsp_client
    )

    print(answer)


if __name__ == "__main__":
    main()
