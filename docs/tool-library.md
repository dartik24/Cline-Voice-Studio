# Optional tools

Select an agent and open **Tools and approvals**. Use **All** or **None** beside a section to change the whole section, or check **Enabled** for individual tools. [Section controls](studio.md#agent-tools) include tools hidden by filters. Review **In effect** and click **Save**. The 66 additions start disabled. Only enabled tools are offered to the model, so a smaller selection also keeps the prompt shorter. Start a new turn to pick up additions.

![Visual inspection tools in Studio](tools.png)

**Standard** uses the [usual approval settings](studio.md#tool-approvals). Use **Plan** for inspection and **Act** for changes or running code. **Chat** has no tools. Use paths relative to the agent's sandbox for file tools.

## Try it in stages

1. **Check an interface.** Enable **Capture window** and **Compare screenshots**. Ask “Capture my game window and check whether the score is readable.” Choose the window and review the preview. Change the game state yourself, then ask “Capture it again and compare the last two frames.” A vision model can describe the interface. A text model can report pixel differences. Studio does not send keyboard or mouse input to that window.
2. **Explore a project.** Try **Project map**, **Find references** and **Generate test cases**. Ask “Map the project, find uses of calculate_score and suggest edge cases.” These tools can inspect source without running it.
3. **Test a trusted change.** In Act, enable **Checkpoint** and **Restore checkpoint**. Ask for a checkpoint before editing. For Python unittest projects, enable **Global commands** and **Run Python tests** only if you trust the code. Ask to run the tests and review the result before restoring or merging.
4. **Research a claim.** Use **Search local documents** or **Compare papers** on local files. To check a public DOI, enable **Verify citation**. Review the DOI before approving the online query.
5. **Measure performance.** Ask **Frame analysis** to analyze frame durations such as `[16, 17, 16, 80, 17]` in milliseconds. For inference, use **Inference monitor** and **GPU monitor** to check current allocations and utilization.

## Limits and privacy

- **Captures** require a window choice and review each time. A sequence takes three frames about 400 ms apart. Cancel if the preview contains private data. Some accelerated or protected windows may return blank frames. Studio uses [Windows PrintWindow](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-printwindow) without a desktop fallback.
- **Image sharing** sends approved frames to the selected vision model for that turn. Studio keeps the last two shared frames in session memory for comparison. A model's written description can remain in chat. To read text from a sandbox image, use **Read image text** with [Windows OCR](https://learn.microsoft.com/en-us/uwp/api/windows.media.ocr.ocrengine) or an installed Tesseract. Generated previews, sprite sheets and plots need a new PNG filename.
- **Host execution** requires Act, Global commands and approval for each optional host tool. Child agents cannot run them. Python tests and scripts start in the sandbox with your Windows permissions and can affect other files or access the network. Git blame reads the original project's committed history. Restoring a checkpoint cannot undo host side effects.
- **Checkpoints** keep one temporary restore point per live worker session, up to 128 MiB and 50,000 files. Restoring replaces changed files and removes new working files in the sandbox, including files newly ignored by Git. Existing protected files, dependency folders, generated directories and links are excluded. The normal workspace copy and merge review still use `.gitignore`. [Keep sandboxes](studio.md#private-sandboxes) saves the working files across restarts. Temporary checkpoints expire on exit.
- **Source analysis** indexes up to 2,000 files, 512 KiB per source file and 8 MiB total. References, import graphs and potential dead code are hints. Semantic search tries the installed local [Ollama embedding model](https://docs.ollama.com/api/embed) named `embeddinggemma` or the name in `STUDIO_EMBED_MODEL`. It reports a keyword fallback if embeddings are unavailable. Studio does not download an embedding model.
- **Research** sends public search terms or DOIs to [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) for the five rows marked Crossref. Search results cover up to eight matches. The graph lists outgoing DOI references. Metadata alone cannot establish that a paper supports a claim. Local comparisons use extracted text and excerpts, which can omit scans, figures and formulas.
- **Consultation** sends only the question to a peer on the same local engine, without its private chat or tools. Comparison requests the same question from both models. **Inference monitor** uses [Ollama's running model list](https://docs.ollama.com/api/ps) or the selected server's model catalogue. A listed model may still need to load. GPU readings require NVIDIA's `nvidia-smi`.
- **Game measurements** use supplied durations, scores or geometry. Layout analysis takes an exported JSON rectangle list. Live captures alone do not measure frame rate or supply UI bounds.

## Development

| Tool | What it does | Access |
| --- | --- | --- |
| Project index (`project_index`) | Index sandbox source files and report file counts, extensions and symbol totals. | Standard |
| Project map (`project_map`) | Summarize sandbox source files, symbols and imports. Optionally focus on one relative path. | Standard |
| Semantic search (`semantic_search`) | Rank code by meaning with a local embedding model, with ranked keyword fallback. | Standard |
| Dependency graph (`dependency_graph`) | List import edges for indexed source files. | Standard |
| Find references (`find_references`) | Locate references to an identifier with file names and line numbers. | Standard |
| Potential dead code (`detect_dead_code`) | Find declarations without other indexed references. Heuristic only. | Standard |
| Duplicate code (`detect_duplicates`) | Find repeated six-line code blocks. | Standard |
| Code complexity (`analyze_complexity`) | Rank Python functions by decision count. | Standard |
| Generate documentation (`generate_documentation`) | Draft Markdown API documentation from a Python source file. | Standard |
| Inspect API (`inspect_api`) | Read Python signatures, classes and docstrings without imports. | Standard |
| Git blame (`git_blame`) | Read committed line attribution from the original Git project for one relative file. Requires Global commands. | Global commands, always ask |

## Testing

| Tool | What it does | Access |
| --- | --- | --- |
| Checkpoint (`checkpoint`) | Save one temporary restore point for working files in this open sandbox. Replaces the previous point. | Sandbox write |
| Restore checkpoint (`rollback`) | Revert sandbox edits and remove new working files since the checkpoint. Does not change the original. | Sandbox write, always ask |
| Run Python tests (`run_tests`) | Run Python unittest discovery in a sandbox folder with host permissions. Default is project root. | Global commands, always ask |
| Profile Python (`performance_profile`) | Run a Python script under cProfile with host permissions. | Global commands, always ask |
| Profile allocations (`memory_profile`) | Run a Python script and report Python allocation peaks with host permissions. | Global commands, always ask |
| Line coverage (`code_coverage`) | Run Python unittest discovery and measure executed project lines with host permissions. | Global commands, always ask |
| Compare runtimes (`benchmark_compare`) | Run two Python scripts three times each with host permissions and compare median times. | Global commands, always ask |
| Generate test cases (`generate_test_cases`) | Suggest boundary inputs from Python function signatures and comparison constants. | Standard |
| Parse traceback (`parse_traceback`) | Extract exception and stack frames from a local text log. | Standard |
| Validate output (`validate_output`) | Compare two text files and report the first differences. | Standard |
| Monitor log (`monitor_logs`) | Read a log tail and follow new lines briefly. | Standard |

## Visual inspection

| Tool | What it does | Access |
| --- | --- | --- |
| Capture window (`capture_window`) | Ask the user to select a window and preview a screenshot for this chat. | Select and share |
| Capture region (`capture_region`) | Ask the user to select a window and crop an area for this chat. | Select and share |
| Capture sequence (`capture_sequence`) | Ask the user to share a short series of frames from a selected window. | Select and share |
| Compare screenshots (`compare_screenshots`) | Measure changed pixels between the last two shared frames or two sandbox images. | Standard |
| Analyze layout (`analyze_layout`) | Flag overlapping and clipped rectangles in a JSON UI export with width, height and elements containing x,y,width,height. | Standard |
| Read image text (`ocr_image`) | Extract text locally using Windows OCR or an installed Tesseract fallback. | Standard |
| Inspect image (`inspect_image`) | Read size, color and transparency statistics for a sandbox image. | Standard |
| Generate preview (`generate_preview`) | Render a scaled image or plain text preview to a new sandbox PNG. | Sandbox write |

## Research

| Tool | What it does | Access |
| --- | --- | --- |
| Search papers (`search_papers`) | Search Crossref by public keywords and return titles, authors, years and DOI links. | Crossref |
| Verify citation (`verify_citation`) | Look up a DOI in Crossref to check bibliographic metadata. | Crossref |
| Citation graph (`citation_graph`) | List outgoing DOI references and citation count from Crossref. | Crossref |
| Research timeline (`research_timeline`) | Search Crossref and order matching publications by date. | Crossref |
| Literature matrix (`literature_matrix`) | Compare publication metadata from Crossref for public keywords. | Crossref |
| Extract equations (`extract_equations`) | Find equation-like text and LaTeX in a PDF or text file. | Standard |
| Compare papers (`compare_papers`) | Compare terms and method or result excerpts in two PDFs or text files. | Standard |
| Compare documents (`compare_documents`) | Compare two local text or PDF documents. | Standard |
| Search local documents (`local_knowledge_search`) | Find matching passages in local PDFs, Markdown and text documents. | Standard |

## Math

| Tool | What it does | Access |
| --- | --- | --- |
| Calculator (`calculator`) | Evaluate arithmetic including powers, square root, log and trigonometry. | Standard |
| Symbolic math (`symbolic_math`) | Expand a polynomial in x, differentiate, integrate or solve up to quadratic. Use * for multiplication. | Standard |
| Statistics (`statistical_analysis`) | Compute mean, median, standard deviation and quartiles. | Standard |
| Plot data (`plot_data`) | Write a line plot of numeric values to a new sandbox PNG. | Sandbox write |
| Dataset profile (`dataset_profile`) | Summarize CSV or TSV fields, missing cells and numeric ranges. | Standard |
| Unit converter (`unit_converter`) | Convert length, time, temperature, mass, speed or storage units. | Standard |
| Fit curve (`curve_fitting`) | Fit a polynomial of degree 1 to 5 to x and y values. | Standard |
| Monte Carlo (`monte_carlo`) | Bootstrap a sample mean and estimate a 95 percent interval. | Standard |

## Games

| Tool | What it does | Access |
| --- | --- | --- |
| Measure FPS (`measure_fps`) | Calculate FPS and frame timing from an array of frame durations in milliseconds. | Standard |
| Frame analysis (`frame_analysis`) | Find slow frames and frame pacing variation from frame durations in milliseconds. | Standard |
| Inspect assets (`inspect_assets`) | Inventory image, sound and model files in this sandbox. | Standard |
| Sprite sheet (`sprite_sheet`) | Pack sandbox images in order into a new PNG grid. | Sandbox write |
| Inspect 3D model (`inspect_3d_model`) | Summarize Wavefront OBJ geometry, bounds and face counts. | Standard |
| Collision test (`collision_test`) | Check two axis-aligned rectangles given as x,y,width,height arrays. | Standard |
| Simulate game logic (`simulate_game_logic`) | Run a headless Python simulation script with host permissions. | Global commands, always ask |
| Balance analysis (`balance_analysis`) | Calculate win rates and score variation from game scores and a winning threshold. | Standard |

## Agents

| Tool | What it does | Access |
| --- | --- | --- |
| Context inspector (`context_inspector`) | Report context limit, last measured usage and estimated prompt composition without private content. | Standard |
| Search memory (`memory_search`) | Search eligible saved notes using this agent's existing memory permissions. | Standard |
| Task checklist (`task_planner`) | Set a temporary checklist or read it back. Prefix finished items with [x]. | Standard |
| Agent consultation (`agent_consult`) | Seek an independent tool-free opinion from an agent number using its local model and only the supplied question. | Local model, always ask |
| Verify work (`verify_work`) | Check expected sandbox files against an optional literal requirement and the current checklist. | Standard |

## Diagnostics

| Tool | What it does | Access |
| --- | --- | --- |
| GPU monitor (`gpu_monitor`) | Read NVIDIA utilization and video memory with nvidia-smi. | Standard |
| System resources (`system_resources`) | Measure local CPU load and available physical RAM. | Standard |
| Model benchmark (`model_benchmark`) | Time a fixed short tool-free generation on this local model. | Local model, always ask |
| Compare models (`model_compare`) | Compare local model replies and speed for a question on this and another agent's model. | Local model, always ask |
| Estimate context (`context_estimator`) | Estimate available context and the cost of an optional text sample. | Standard |
| Inference monitor (`inference_monitor`) | List models and any context or memory details the selected server reports. | Standard |
