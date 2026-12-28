"""Identify story planner nodes and verify their saved owner, model and prompt."""


def is_planner_node(node: dict) -> bool:
    data = node.get("data")
    return (
        node.get("type") == "text"
        and isinstance(data, dict)
        and data.get("storyKey") == "plan"
        and data.get("storyTask") is True
        and isinstance(data.get("storyOwner"), str) and bool(data["storyOwner"])
        and isinstance(data.get("storyRun"), str) and bool(data["storyRun"])
    )


def saved_planner_matches(nodes: list[dict], node_id: str, prompt: str, model_code: str) -> bool:
    by_id = {node.get("id"): node for node in nodes if isinstance(node, dict)}
    child = by_id.get(node_id)
    if not child or not is_planner_node(child):
        return False
    owner = by_id.get(child["data"]["storyOwner"]) or {}
    if owner.get("type") != "text" or (owner.get("config") or {}).get("output_mode") != "story_production":
        return False
    # Older run-node documents carry the full data of the dispatched child only.
    # Match the saved child, including its model and effective prompt.
    config = child.get("config") or {}
    inputs = child.get("inputs") or {}
    execution = config.get("execution")
    execution = execution if isinstance(execution, dict) else {}
    saved_prompt = execution.get("prompt") or inputs.get("prompt")
    saved_model = (
        execution.get("model_code") or inputs.get("model") or child.get("model") or config.get("model")
    )
    return (
        saved_model == model_code
        and isinstance(saved_prompt, str)
        and saved_prompt.strip() == prompt.strip()
    )


def is_owned_planner(user_id: int, context: dict | None, prompt: str, model_code: str) -> bool:
    if not isinstance(context, dict) or not isinstance(context.get("node_id"), str):
        return False
    canvas_id = context.get("canvas_id")
    if type(canvas_id) is not int or canvas_id <= 0:
        return False
    from applications.hidata_backend.hidata_canvas_backend.src.mapper.canvas_mapper import CanvasMapper

    nodes = CanvasMapper.get_owned_planner_nodes(
        user_id=user_id, canvas_id=canvas_id, canvas_no=context.get("canvas_no"), node_id=context["node_id"]
    )
    return saved_planner_matches(nodes or [], context["node_id"], prompt, model_code)
