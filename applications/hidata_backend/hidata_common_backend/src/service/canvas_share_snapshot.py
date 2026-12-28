"""Capture a node's upstream production graph without unrelated project content."""
from copy import deepcopy
from hashlib import sha256

from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


def share_source_key(project_key: str, node_id: str | None) -> str:
    return "share-" + sha256(f"{project_key}\0{node_id or ''}".encode()).hexdigest()


def select_share_graph(nodes, edges, node_id):
    nodes, edges = deepcopy(nodes), deepcopy(edges)
    if not nodes:
        raise BusinessException("空画布不能分享，请先添加节点", 422)
    for node in nodes:
        kind = {"music": "audio", "audio": "audio", "image": "image", "video": "video"}.get(node.get("type"))
        output = node_output(node)
        if kind and output:
            node["outputs"] = {**(node.get("outputs") or {}), f"{kind}_url": output}
    if node_id is None:
        return nodes, edges
    def endpoint(value):
        if isinstance(value, dict):
            return str(value.get("node_id") or value.get("id") or value.get("nodeId") or "")
        return str(value or "")

    edges = [{**edge, "source": endpoint(edge.get("source") or edge.get("from")),
              "target": endpoint(edge.get("target") or edge.get("to"))} for edge in edges]
    by_id = {node["id"]: node for node in nodes}
    if node_id not in by_id:
        raise BusinessException("分享节点不存在，请保存画布后重试", 404)
    selected = {node_id}
    while True:
        upstream = {edge["source"] for edge in edges if edge["target"] in selected}
        expanded = selected | (upstream & by_id.keys())
        if expanded == selected:
            break
        selected = expanded
    return (
        [node for node in nodes if node["id"] in selected],
        [edge for edge in edges if edge["source"] in selected and edge["target"] in selected],
    )


def node_output(node):
    outputs = node.get("outputs") or {}
    return (node.get("outputUrl") or outputs.get("image_url") or outputs.get("video_url")
            or outputs.get("audio_url") or outputs.get("cdn") or (node.get("data") or {}).get("src")
            or outputs.get("output_url") or "")
