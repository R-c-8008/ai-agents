# AI Agents Project

AI Agents Project - Intelligent agents for various automation tasks

## Overview

This project provides a framework for creating and managing AI agents that can automate various tasks. The system includes a base agent architecture and specialized agents for different automation needs.

## Run the Home Camera Monitor

The web app can monitor up to eight browser webcams and RTSP/IP cameras concurrently. For network cameras, install `web-app/requirements-network-cameras.txt`; add a camera using its RTSP URL on a private/local network. URLs and credentials are held in memory only, not saved in SQLite. Fire/smoke and person detection are experimental and advisory; person detection does not identify people or intent. Reduced frames are sent to the app server every 3 seconds and processed in memory, not stored. Remote hosting sends frames off-device. This is not a certified alarm or security system and can miss or falsely detect events.

```powershell
python -m pip install -r web-app/requirements-web.txt
python -m pip install -r web-app/requirements-fire.txt
python -m pip install -r web-app/requirements-network-cameras.txt
$env:SECRET_KEY = "replace-with-a-long-random-secret"
python web-app\api.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000), create an account, and allow camera access. Browser camera access requires `localhost` or HTTPS. The app creates `web-app/users.db` on first run; keep this file private because it contains account data and event history. Network camera URLs must point to a private/local network. Browser streams stop if you reload the page; add them again after reload. Network streams also stop when the browser page closes, and URLs are not persisted, so re-add RTSP cameras afterward.

The pretrained weights download on the first fire-detection request (~20 MB) from the pinned [model repository](https://huggingface.co/SalahALHaismawi/yolov26-fire-detection/tree/a15cd847ddd587e16ca1c77ae21bd6a352c972ef) and are verified by SHA-256 before loading. The model card lists MIT weights and CC BY 4.0 training data; the Ultralytics runtime is AGPL-3.0, so review licensing before distributing the app. Fire alerts are advisory only. The app does not place phone calls or contact emergency services.

## Features

- 🤖 Base agent framework with extensible architecture
- 🔄 Task Automation Agent for repetitive workflows
- 📷 Concurrent browser-webcam and RTSP/IP camera monitoring (up to 8 cameras)
- 📊 Task tracking and history
- ✅ Comprehensive test coverage
- 🚀 Easy to extend with new agent types

## Project Structure

```
ai-agents/
├── src/
│   └── agents/
│       ├── __init__.py
│       ├── base_agent.py           # Base agent class
│       └── task_automation_agent.py # Task automation implementation
├── tests/
│   ├── __init__.py
│   ├── test_base_agent.py          # Tests for base agent
│   └── test_task_automation_agent.py # Tests for automation agent
├── examples/
│   └── task_automation_example.py   # Usage examples
└── requirements.txt
```

## Installation

1. Clone the repository:
```bash
git clone https://github.com/R-c-8008/ai-agents.git
cd ai-agents
```

2. Install dependencies:
```bash
pip install -r requirements.txt
```

## Usage

### Basic Example

```python
from src.agents.task_automation_agent import TaskAutomationAgent

# Create an agent
agent = TaskAutomationAgent()

# Execute a task
result = agent.execute("Process data from database")
print(result)

# Check status
status = agent.get_status()
print(f"Tasks completed: {agent.tasks_completed}")
```

### Running Examples

```bash
python examples/task_automation_example.py
```

## Creating Custom Agents

Extend the `BaseAgent` class to create your own agents:

```python
from src.agents.base_agent import BaseAgent
from typing import Dict, Any

class MyCustomAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="MyCustomAgent",
            description="My custom agent description"
        )
    
    def execute(self, task: str, **kwargs) -> Dict[str, Any]:
        # Your custom logic here
        return {"status": "success", "result": "Task completed"}
```

## Testing

Run tests with pytest:

```bash
pytest tests/ -v
```

## Development

### Code Quality

Run linting:
```bash
flake8 .
```

Format code:
```bash
black .
```

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## License

This project is licensed under the MIT License - see the LICENSE file for details.

## Roadmap

- [x] Base agent framework
- [x] Task Automation Agent
- [x] Web Scraping Agent
- [x] Data Analysis Agent
- [x] Integration with LLMs (OpenAI, Claude)
- [ ] Agent orchestration and chaining
- [ ] Web API interface

## Author

Raghavendra Chary Kurella
- GitHub: [@Raghavendracharykurella](https://github.com/Raghavendracharykurella)
