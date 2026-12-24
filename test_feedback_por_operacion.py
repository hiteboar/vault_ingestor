from pathlib import Path

def test_feedback_por_operacion():
    app_path = Path(__file__).parent / "vault_mobile" / "App.js"
    content = app_path.read_text(encoding="utf-8")

    states = [
        "linking",
        "connectingInvite",
        "downloading",
        "downloadProgress",
        "creatingFolder",
        "deletingFolder",
        "creatingInvite"
    ]
    for state in states:
        assert state in content, f"Falta el estado o variable {state}"
        assert f"set{state[0].upper()}{state[1:]}" in content, f"Falta el setter para {state}"

    assert "if (linking) return;" in content
    assert "if (creatingInvite) return;" in content
    assert "deleting || downloading" in content or "downloading || deleting" in content
    assert "Descargando…" in content
    assert "downloadProgress.done" in content
    assert "downloadProgress.total" in content

    assert "setLinking(false)" in content
    assert "setConnectingInvite(false)" in content
    assert "setDownloading(false)" in content
    assert "setCreatingFolder(false)" in content
    assert "setDeletingFolder(false)" in content
    assert "setCreatingInvite(false)" in content

    link_idx = content.find("const handleLink")
    logout_idx = content.find("const handleLogout")
    if link_idx != -1 and logout_idx != -1:
        chunk1 = content[link_idx:logout_idx]
        assert "setLoading(true)" not in chunk1

    connect_idx = content.find("const handleConnectInvite")
    state_idx = content.find("// Data & Role state")
    if connect_idx != -1 and state_idx != -1:
        chunk2 = content[connect_idx:state_idx]
        assert "setLoading(true)" not in chunk2
