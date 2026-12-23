# Liminal Studio backlog

These items are deferred. No release dates have been set.

## Inference engines and GPU management

The [engine selector](docs/studio.md#inference-engines) supports Ollama, Basalt, LM Studio and vLLM. Next steps include setup, hardware testing and finer control over GPU memory.

- Add optional Basalt-Ada installation and profiles for upstream Basalt, Basalt-RTX40 and community builds. Explore llama.cpp and SGLang.
- Show load state, GPU cost and manual **Unload** and **Stop** controls. Distinguish loaded models from installed ones across all providers.
- Measure free VRAM during switches. Queue model loads when another agent needs the GPU, verify recovery after startup failure and preserve external servers.
- Test voice, streaming, tool calls, vision, delegation, context compression, memory and approvals on each live engine. Current automated coverage uses simulated servers.
- Benchmark Qwen4-35B-A3B at 32K context on the RTX 4060 Ti 16 GB with Basalt-Ada. Compare time to first audio, generation speed and memory use against Ollama.

## Linux desktop support

Keep one native Qt application for Windows and Linux. Preserve the current Windows setup, saved profiles and voice workflow.

- Add Linux setup, launch scripts and automated tests. Start with Ubuntu and Linux Mint.
- Isolate platform-specific paths, process management, desktop shortcuts, fonts and audio handling.
- Verify Whisper, Piper, playback interruption, Ollama discovery and agent tools on Linux.
- Test sandbox boundaries, review and merge behavior, screen capture on Wayland and X11, and OCR.

## Cross-platform agent sandboxes with restricted networking

Offer isolated command execution on Windows and Linux. Evaluate rootless Podman with WSL 2 on Windows and native containers on Linux, with Docker as an alternative. Keep the current working-copy mode available without a container runtime.

- Give each agent a separate container with write access only to its own project copy and temporary storage. Keep Ollama and voice services on the host. Preserve review, merge, retention and deletion workflows.
- Offer four network modes per agent. Default to **Research only**, with direct networking disabled and approved searches and page fetches handled by Studio. **Offline** also blocks research. **Restricted** adds approved package downloads through Studio. **Unrestricted** allows direct network access.
- Review outbound queries and URLs for sensitive data. Network isolation alone cannot prevent disclosure through approved research tools.
- Disable host commands and other host execution tools for isolated agents. Exclude host credentials and runtime sockets, limit resources and prevent children from gaining broader permissions. If isolation fails, stop execution without falling back to the host.
- Add optional installer setup and test isolation on both platforms, including access to other agents' files, host services and the local network.

## Local image generation

Add an optional ComfyUI connection alongside Ollama. Keep generation accessible through voice and chat without requiring a browser.

- Start with a local text-to-image workflow and model selection. Use the existing per-agent tool permissions and approval controls.
- Show progress and previews in chat. Save generated assets in the requesting agent’s sandbox for review and merge.
- Coordinate GPU use across agents and engines. Revisit manual server controls and model unloading as part of this work.
- Consider image editing, inpainting, upscaling and game asset workflows after basic generation works.
