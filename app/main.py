
import argparse
import os
import json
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


def load_skills():
    skills_dir = Path(".claude/skills")
    skills = {}

    if not skills_dir.exists():
        return skills

    for skill_file in skills_dir.glob("*/SKILL.md"):
        content = skill_file.read_text(encoding="utf-8")

        parts = content.split("---", 2)

        if len(parts) < 3:
            continue

        frontmatter = parts[1]
        body = parts[2].strip()

        name = skill_file.parent.name
        description = ""

        for line in frontmatter.splitlines():
            if line.startswith("name:"):
                name = line.split(":", 1)[1].strip().strip("'\"")

            elif line.startswith("description:"):
                description = (
                    line.split(":", 1)[1].strip().strip("'\"")
                )

        skills[skill_file.parent.name] = {
            "name": name,
            "description": description,
            "body": body
        }

    return skills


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

    skills = load_skills()

    messages = []

    # Tell the model about all available skills.
    if skills:
        skill_description = "\n".join(
            f"- {skill['name']}: {skill['description']}"
            for skill in skills.values()
        )

        messages.append({
            "role": "system",
            "content": (
                "You have access to the following skills:\n\n"
                + skill_description
            )
        })

    # Check whether the user's prompt invokes a skill.
    prompt = args.p

    if prompt.startswith("/"):
        command = prompt.split(maxsplit=1)[0][1:]

        if command in skills:
            prompt = skills[command]["body"]

    messages.append({
        "role": "user",
        "content": prompt
    })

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
            raise RuntimeError("No choices in response")

        message = chat.choices[0].message

        messages.append(
            message.model_dump(exclude_none=True)
        )

        if not message.tool_calls:
            print(message.content or "")
            break

        for tool_call in message.tool_calls:
            function_name = tool_call.function.name
            arguments = json.loads(
                tool_call.function.arguments
            )

            if function_name == "Read":
                file_path = arguments["file_path"]
                result = Path(file_path).read_text()

            elif function_name == "Write":
                file_path = arguments["file_path"]
                content = arguments["content"]

                Path(file_path).parent.mkdir(
                    parents=True,
                    exist_ok=True
                )

                Path(file_path).write_text(content)

                result = "File written successfully"

            elif function_name == "Bash":
                command = arguments["command"]

                process = subprocess.run(
                    command,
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
