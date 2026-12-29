# Claude Code CLI – Python Implementation

A Python-based implementation of an AI-powered coding assistant inspired by Claude Code. This project explores AI agents, tool execution, context management, and language server integration.

## 🚀 Features

- **AI Agent Loop:** Handles model responses and executes tool calls.
- **File Operations:** Read and write project files.
- **Bash Execution:** Execute terminal commands through the agent.
- **Custom Skills:** Supports reusable skills and slash commands.
- **Forked Subagents:** Run skills in separate execution contexts.
- **LSP Integration:** Navigate code using Go to Definition and Find References.
- **Diagnostic Feedback:** Collect asynchronous language-server diagnostics and provide new issues to the AI model.
- **OpenRouter Integration:** Connect to LLMs through the OpenAI-compatible API.

## 🛠️ Tech Stack

- Python
- OpenAI Python SDK
- OpenRouter API
- Language Server Protocol (LSP)
- JSON / JSON-RPC
- Shell scripting

## ⚙️ Configuration

Set the following environment variables:

- `OPENROUTER_API_KEY` – Your OpenRouter API key.
- `OPENROUTER_BASE_URL` – OpenRouter API endpoint.
- `OPENROUTER_MODEL` – Model to use.

Keep API keys private. Never commit your `.env` file or credentials.

## ▶️ Running the Project

Run the program using the provided launcher:

```bash
./your_program.sh -p "Your coding task here"
```

## 🎯 Project Objective

To understand and implement the architecture of an AI coding agent, including tool calling, context handling, autonomous execution, subagents, and real-time code intelligence through LSP.

## 👩‍💻 Author

Gurleen Kaur  
Mechanical Engineering | IIT Jodhpur

---

**Built as a hands-on exploration of AI agents and developer tools.**
