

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


def main():
    p = argparse.ArgumentParser()
    p.add_argument("-p", required=True)
    args = p.parse_args()

    if not API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY is not set.")

    client = OpenAI(
        api_key=API_KEY,
        base_url=BASE_URL
    )

    # Skill invocation and argument substitution
    prompt = args.p

    if prompt.startswith("/"):
        parts = prompt[1:].split(maxsplit=1)

        skill_name = parts[0]
        skill_arguments = parts[1] if len(parts) > 1 else ""

        skill_args_list = skill_arguments.split()

        skill_path = (
            Path(".claude")
            / "skills"
            / skill_name
            / "SKILL.md"
        )

        skill_content = skill_path.read_text()

        sections = skill_content.split("---", 2)
        skill_body = sections[2].strip()

        # Replace positional placeholders first
        for i, value in enumerate(skill_args_list):
            skill_body = skill_body.replace(
                f"$ARGUMENTS[{i}]",
                value
            )

        # Replace missing positional placeholders
        skill_body = re.sub(
            r"\$ARGUMENTS\[\d+\]",
            "",
            skill_body
        )

        # Replace $0, $1, etc.
        for i, value in enumerate(skill_args_list):
            skill_body = skill_body.replace(
                f"${i}",
                value
            )

        # Replace missing positional placeholders
        skill_body = re.sub(
            r"\$\d+",
            "",
            skill_body
        )

        # Replace full arguments string last
        skill_body = skill_body.replace(
            "$ARGUMENTS",
            skill_arguments
        )

        prompt = skill_body

    messages = [
        {"role": "user", "content": prompt}
    ]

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
