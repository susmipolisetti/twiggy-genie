"""Static contract checks for MCP tool registration (no SDK runtime required)."""
import ast
from pathlib import Path


def test_exactly_eight_mcp_tools_are_declared():
    source = Path(__file__).parents[1] / "services" / "api" / "app" / "mcp_server.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    names = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if (isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and isinstance(decorator.func.value, ast.Name)
                    and decorator.func.value.id == "mcp"
                    and decorator.func.attr == "tool"):
                names.append(node.name)
    assert names == [
        "search_restaurants", "get_menu", "add_to_cart", "view_cart",
        "preview_order", "place_order", "track_order", "cancel_order",
    ]


def test_mcp_tool_functions_do_not_accept_user_id():
    source = Path(__file__).parents[1] / "services" / "api" / "app" / "mcp_server.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and any(
            isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
            and isinstance(d.func.value, ast.Name) and d.func.value.id == "mcp"
            and d.func.attr == "tool" for d in node.decorator_list
        ):
            assert all(arg.arg != "user_id" for arg in node.args.args)
