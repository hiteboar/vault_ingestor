import os
import json
import shutil
import subprocess
import xml.etree.ElementTree as ET
import pytest

def test_app_json_registers_plugin():
    if not shutil.which("node"):
        pytest.skip("Node.js no está instalado en el PATH")
        
    app_json_path = os.path.join("vault_mobile", "app.json")
    assert os.path.exists(app_json_path), "Falta vault_mobile/app.json"
    
    with open(app_json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    
    plugins = data.get("expo", {}).get("plugins", [])
    assert "./plugins/withSharingShortcuts" in plugins, "app.json no registra ./plugins/withSharingShortcuts en expo.plugins"

def test_shortcuts_xml_structure_and_sibling():
    if not shutil.which("node"):
        pytest.skip("Node.js no está instalado en el PATH")

    cmd = [
        "node",
        "-e",
        "const plugin = require('./vault_mobile/plugins/withSharingShortcuts'); console.log(plugin.buildShortcutsXml());"
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    xml_content = result.stdout.strip()
    
    assert xml_content, "El XML generado está vacío"
    
    root = ET.fromstring(xml_content)
    assert root.tag == "shortcuts", f"El elemento raíz debe ser 'shortcuts', no '{root.tag}'"
    
    shortcuts_children = list(root)
    
    shortcut_elems = [c for c in shortcuts_children if c.tag == "shortcut"]
    share_target_elems = [c for c in shortcuts_children if c.tag == "share-target"]
    
    assert len(shortcut_elems) == 1, "Debe existir exactamente un elemento <shortcut>"
    assert len(share_target_elems) == 1, "Debe existir exactamente un elemento <share-target>"
    
    for st in share_target_elems:
        assert st.attrib.get("{http://schemas.android.com/apk/res/android}targetClass") == "com.pccom.vaultingestor.MainActivity"
        mimeTypes = [d.attrib.get("{http://schemas.android.com/apk/res/android}mimeType") for d in st.findall("data")]
        assert "image/*" in mimeTypes
        assert "video/*" in mimeTypes

def test_idempotent_manifest_metadata():
    if not shutil.which("node"):
        pytest.skip("Node.js no está instalado en el PATH")

    script = """
    const plugin = require('./vault_mobile/plugins/withSharingShortcuts');
    const manifest = {
        manifest: {
            application: [{
                activity: [{
                    $: { 'android:name': '.MainActivity' },
                    'meta-data': []
                }]
            }]
        }
    };
    const res1 = plugin.addShortcutsMetaData(JSON.parse(JSON.stringify(manifest)));
    const res2 = plugin.addShortcutsMetaData(JSON.parse(JSON.stringify(res1)));
    
    const metaDataList = res2.manifest.application[0].activity[0]['meta-data'];
    console.log(JSON.stringify(metaDataList));
    """
    cmd = ["node", "-e", script]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    meta_list = json.loads(result.stdout.strip())
    
    shortcuts_meta = [m for m in meta_list if m.get(chr(36), {}).get(chr(97) + chr(110) + chr(100) + chr(114) + chr(111) + chr(105) + chr(100) + chr(58) + chr(110) + chr(97) + chr(109) + chr(101)) == 'android.app.shortcuts' or m.get(chr(46)) and m[chr(46)].get('android:name') == 'android.app.shortcuts']
    assert len(shortcuts_meta) == 1, f"La meta-data debe agregarse de forma idempotente (encontradas: {len(shortcuts_meta)})"
    assert shortcuts_meta[0]['$']['android:resource'] == '@xml/shortcuts'
