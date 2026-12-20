"""Display a bounded description of a tool request without storing tool results."""
import json
import re


# Derive public labels from actual tool calls, never private reasoning or arguments.
LIVE = {
    tool: label for label, names in (
        ("Coding", "editor apply_patch"),
        ("Reading files", "read_files read_document read_pdf read_spreadsheet"),
        ("Running command", "run_commands sandbox_command"),
        ("Searching the web", "web_search fetch_web_content"),
        ("Searching code", "search_codebase semantic_search find_references"),
        ("Mapping project", "project_index project_map dependency_graph"),
        ("Checking code", "detect_dead_code detect_duplicates analyze_complexity inspect_api"),
        ("Writing docs", "generate_documentation"),
        ("Checking history", "git_blame"),
        ("Saving checkpoint", "checkpoint"),
        ("Restoring files", "rollback"),
        ("Running tests", "run_tests code_coverage collision_test"),
        ("Profiling", "performance_profile memory_profile benchmark_compare"),
        ("Designing tests", "generate_test_cases"),
        ("Reading logs", "parse_traceback monitor_logs"),
        ("Checking output", "validate_output verify_work"),
        ("Sharing window", "capture_window capture_region capture_sequence"),
        ("Checking visuals", "compare_screenshots analyze_layout ocr_image inspect_image"),
        ("Rendering preview", "generate_preview sprite_sheet plot_data"),
        ("Researching", "search_papers verify_citation citation_graph research_timeline literature_matrix"),
        ("Reading documents", "extract_equations compare_papers compare_documents local_knowledge_search"),
        ("Calculating", "calculator symbolic_math statistical_analysis unit_converter curve_fitting monte_carlo"),
        ("Analyzing data", "dataset_profile measure_fps frame_analysis balance_analysis"),
        ("Checking assets", "inspect_assets inspect_3d_model"),
        ("Simulating", "simulate_game_logic"),
        ("Checking context", "context_inspector context_estimator"),
        ("Checking memory", "memory_search"),
        ("Planning", "task_planner"),
        ("Consulting agent", "agent_consult"),
        ("Delegating", "delegate_tasks"),
        ("Removing agents", "delete_children"),
        ("Loading skill", "load_skill"),
        ("Checking resources", "gpu_monitor system_resources inference_monitor"),
        ("Testing models", "model_benchmark model_compare"),
    ) for tool in names.split()
}


COMPLETED = {
    "load_skill":"Loaded skill",
    "delete_children":"Deleted child agents",
    "delegate_tasks":"Collected child reports",
    "editor":"Edited file", "apply_patch":"Applied patch", "read_files":"Read files",
    "search_codebase":"Searched code", "run_commands":"Ran global command",
    "sandbox_command":"Ran sandbox command", "web_search":"Searched the web",
    "fetch_web_content":"Fetched web content", "read_pdf":"Read PDF",
    "read_document":"Read document", "read_spreadsheet":"Read spreadsheet",
}
PRIVATE = re.compile(
    r"(?i)password|passwd|secret|api[ _-]?key|token|authorization|bearer|credential|private[ _-]?key|"
    r"(?:sk-|ghp_|github_pat_|AKIA)[\w-]{8,}|https?://[^/\s]+@|-----BEGIN .*KEY")


def describe(tool, data):
    if tool == "editor" and isinstance(data,dict):
        lines = ["File   "+str(data.get("path",""))]
        if data.get("insert_line") is not None:
            lines.append("Insert at line "+str(data["insert_line"]))
        for label,key in (("Before","old_text"),("After","new_text")):
            value = data.get(key)
            if value is not None:
                lines.append(label+"\n"+(str(value)[:3500]+(" …" if len(str(value))>3500 else "") or "(empty)"))
        text = "\n\n".join(lines)
    elif tool == "run_commands":
        commands = data.get("commands",data) if isinstance(data,dict) else data
        if not isinstance(commands,list):
            commands = [commands]
        text = "\n".join(c if isinstance(c,str) else json.dumps(c,ensure_ascii=False) for c in commands)
    elif tool == "sandbox_command" and isinstance(data,dict):
        text = str(data.get("operation",""))+"   "+str(data.get("path",""))
    elif tool == "web_search" and isinstance(data,dict):
        text = "Search   "+str(data.get("query",""))
    else:
        text = json.dumps(data,ensure_ascii=False,indent=2)
    text = "\n".join("[Sensitive line hidden]" if PRIVATE.search(line) else line
                     for line in text.splitlines())
    return text[:8000]+("\n[Preview shortened]" if len(text)>8000 else "")
