
import argparse
import os
import json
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

    client = OpenAI(api_key=API_KEY, base_url=BASE_URL)

    messages = [
        {"role": "user", "content": args.p}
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

        # Add assistant response to conversation history
        messages.append(message.model_dump(exclude_none=True))

        # If no tool calls, print final answer and exit
        if not message.tool_calls:
            print(message.content or "")
            break

        # Execute every requested tool
        for tool_call in message.tool_calls:
            function_name = tool_call.function.name
            arguments = json.loads(tool_call.function.arguments)

            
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

            else:
                raise RuntimeError(f"Unknown tool: {function_name}")


            # Send tool result back to the LLM
            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": result
            })


if __name__ == "__main__":
    main()
