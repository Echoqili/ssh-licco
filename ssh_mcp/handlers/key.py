"""Handler for ssh_generate_key."""

from __future__ import annotations

from pathlib import Path

from mcp.types import TextContent

from .context import HandlerContext


async def handle_generate_key(ctx: HandlerContext, args: dict) -> list[TextContent]:
    """Generate a new SSH key pair (RSA or Ed25519)."""
    key_type = args.get("key_type", "ed25519")
    key_size = args.get("key_size", 4096)
    comment = args.get("comment")
    save_path = args.get("save_path")

    if key_type not in ("rsa", "ed25519"):
        return [TextContent(type="text", text=f"Invalid key_type: {key_type}")]
    if key_type == "rsa":
        if isinstance(key_size, bool) or not isinstance(key_size, int) \
                or not 2048 <= key_size <= 8192:
            return [TextContent(
                type="text", text="Invalid key_size: RSA keys must be 2048..8192 bits")]
        key_pair = ctx.key_manager.generate_rsa_key(key_size=key_size, comment=comment)
    else:
        key_pair = ctx.key_manager.generate_ed25519_key(comment=comment)

    if save_path:
        key_path = Path(save_path)
        try:
            ctx.key_manager.save_key(key_pair, key_path)
        except (FileExistsError, ValueError) as e:
            return [TextContent(type="text", text=f"Refusing to save key: {e}")]

    save_info = (
        f"Saved to: {save_path}" if save_path else "Key not saved (provide save_path to persist)"
    )
    return [
        TextContent(
            type="text",
            text=(
                f"Generated {key_type} key pair\n"
                f"Fingerprint: {key_pair.fingerprint}\n"
                f"Public Key:\n{key_pair.public_key}\n"
                f"{save_info}"
            ),
        )
    ]
