
import argparse
import os
import json
import re
import subprocess
from pathlib import Path

from openai import OpenAI

API_KEY = os.getenv("OPENROUTER_API_KEY")
BASE_URL = os.getenv(
    "OPENROUTER_BASE_URL",
    default="https://openrouter.ai/api/v1"
)
MODEL = os.getenv(
    "OPENROUTER_MODEL",
    default="anthropic/claude-haiku-4.5"
)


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

    return name, description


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

    body = body.replace(
        "$ARGUMENTS",
        arguments
    )

    return body


def load_skills(prompt):
    skills_directory = Path(".claude") / "skills"

    available_skills = []

    if skills_directory.exists():
        for skill_file in sorted(
            skills_directory.glob("*/SKILL.md")
        ):
            metadata = get_skill_metadata(skill_file)

            if metadata:
                available_skills.append(metadata)

    # Advertise all available skills.
    system_content = (
        "You have access to the following skills:\n"
    )

    for name, description in available_skills:
        system_content += (
            f"\n- {name}: {description}"
        )

    messages = [
        {
            "role": "system",
            "content": system_content
        }
    ]

    tokens = prompt.split()

    invoked_skills = []
    index = 0

    # Find consecutive skill names at the beginning.
    while index < len(tokens):
        token = tokens[index]

        if not token.startswith("/"):
            break

        skill_name = token[1:]

        skill_path = (
            skills_directory
            / skill_name
            / "SKILL.md"
        )

        if not skill_path.is_file():
            break

        invoked_skills.append(
            (skill_name, skill_path)
        )

        index += 1

    # No skill invoked: send the original prompt.
    if not invoked_skills:
        messages.append({
            "role": "user",
            "content": prompt
        })

        return messages

    # Shared arguments for all invoked skills.
    arguments = " ".join(tokens[index:])

    for skill_name, skill_path in invoked_skills:
        skill_content = skill_path.read_text()
        sections = skill_content.split("---", 2)

        if len(sections) < 3:
            continue

        skill_body = sections[2].strip()

        skill_body = substitute_arguments(
            skill_body,
            arguments
        )

        skill_folder = skill_path.parent.as_posix()

        skill_message = (
            f"Skill: {skill_name} "
            f"(located at {skill_folder})\n"
            "Paths in the instructions below are "
            "relative to that folder.\n"
            "Follow the skill instructions directly. "
            "Do not look for README.md or other files "
            "unless the instructions explicitly require them.\n\n"
            f"{skill_body}"
        )

        messages.append({
            "role": "user",
            "content": skill_message
        })

    return messages


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-p", required=True)
    args = parser.parse_args()

    if not API_KEY:
        raise RuntimeError(
            "OPENROUTER_API_KEY is not set."
        )

    client = OpenAI(
        api_key=API_KEY,
        base_url=BASE_URL
    )

    messages = load_skills(args.p)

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
                            "type": "string",
                            "description": "The path of the file to write to"
                        },
                        "content": {
                            "type": "string",
                            "description": "The content to write to the file"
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
                            "type": "string",
                            "description": "The command to execute"
                        }
                    }
                }
            }
        }
    ]

    while True:
        chat = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=tools
        )

        if not chat.choices:
            raise RuntimeError(
                "No choices in response"
            )

        message = chat.choices[0].message

        messages.append(
            message.model_dump(exclude_none=True)
        )

        if not message.tool_calls:
            print(message.content or "")
            break

        for tool_call in message.tool_calls:
            function_name = tool_call.function.name

            tool_arguments = json.loads(
                tool_call.function.arguments
            )

            if function_name == "Read":
                file_path = Path(
                    tool_arguments["file_path"]
                )

                if file_path.is_dir():
                    file_path = file_path / "SKILL.md"

                if file_path.is_file():
                    result = file_path.read_text()
                else:
                    result = (
                        f"Error: File not found: {file_path}"
                    )

            elif function_name == "Write":
                file_path = Path(
                    tool_arguments["file_path"]
                )

                content = tool_arguments["content"]

                file_path.parent.mkdir(
                    parents=True,
                    exist_ok=True
                )

                file_path.write_text(content)

                result = "File written successfully"

            elif function_name == "Bash":
                command = tool_arguments["command"]

                process = subprocess.run(
                    command,
                    shell=True,
                    capture_output=True,
                    text=True
                )

                result = (
                    process.stdout + process.stderr
                )

                if process.returncode != 0:
                    result += (
                        f"\nCommand exited with code "
                        f"{process.returncode}"
                    )

            else:
                raise RuntimeError(
                    f"Unknown tool: {function_name}"
                )

            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": result
            })


if __name__ == "__main__":
    main()
