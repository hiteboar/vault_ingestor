const {
  withAndroidManifest,
  withDangerousMod,
  withStringsXml,
} = require('@expo/config-plugins');
const fs = require('fs');
const path = require('path');

const SHORTCUTS_XML_CONTENT = `<?xml version="1.0" encoding="utf-8"?>
<shortcuts xmlns:android="http://schemas.android.com/apk/res/android">
    <shortcut
        android:shortcutId="subir_a_vault"
        android:enabled="true"
        android:icon="@mipmap/ic_launcher"
        android:shortcutShortLabel="@string/subir_a_vault"
        android:shortcutLongLabel="@string/subir_a_vault_largo">
        <intent
            android:action="android.intent.action.SEND"
            android:targetPackage="com.pccom.vaultingestor"
            android:targetClass="com.pccom.vaultingestor.MainActivity">
            <category android:name="com.pccom.vaultingestor.category.SUBIR_A_VAULT" />
        </intent>
        <categories android:name="com.pccom.vaultingestor.category.SUBIR_A_VAULT" />
    </shortcut>
    <share-target android:targetClass="com.pccom.vaultingestor.MainActivity">
        <data android:mimeType="image/*" />
        <data android:mimeType="video/*" />
        <category android:name="com.pccom.vaultingestor.category.SUBIR_A_VAULT" />
    </share-target>
</shortcuts>
`;

function buildShortcutsXml() {
  return SHORTCUTS_XML_CONTENT;
}

function addShortcutsMetaData(androidManifest) {
  const application = androidManifest.manifest.application;
  if (!application || !application[0]) {
    return androidManifest;
  }

  const app = application[0];
  if (!app.activity) {
    return androidManifest;
  }

  const mainActivity = app.activity.find(
    (act) => act.$ && (
      act.$['android:name'] === '.MainActivity' ||
      act.$['android:name'] === 'com.pccom.vaultingestor.MainActivity'
    )
  );

  if (mainActivity) {
    if (!mainActivity['meta-data']) {
      mainActivity['meta-data'] = [];
    }

    const existingMetaData = mainActivity['meta-data'].find(
      (item) => item.$ && item.$['android:name'] === 'android.app.shortcuts'
    );

    if (!existingMetaData) {
      mainActivity['meta-data'].push({
        $: {
          'android:name': 'android.app.shortcuts',
          'android:resource': '@xml/shortcuts',
        },
      });
    }
  }

  return androidManifest;
}

const withShortcutsManifest = (config) => {
  return withAndroidManifest(config, async (config) => {
    config.modResults = addShortcutsMetaData(config.modResults);
    return config;
  });
};

const withShortcutsFiles = (config) => {
  return withDangerousMod(config, [
    'android',
    async (config) => {
      const xmlDir = path.join(
        config.modRequest.projectRoot,
        'android',
        'app',
        'src',
        'main',
        'res',
        'xml'
      );
      if (!fs.existsSync(xmlDir)) {
        fs.mkdirSync(xmlDir, { recursive: true });
      }
      const xmlPath = path.join(xmlDir, 'shortcuts.xml');
      fs.writeFileSync(xmlPath, buildShortcutsXml());
      return config;
    },
  ]);
};

const withShortcutsStrings = (config) => {
  return withStringsXml(config, (config) => {
    const existingSubir = config.modResults.resources.string.find(
      (s) => s.$.name === 'subir_a_vault'
    );
    if (!existingSubir) {
      config.modResults.resources.string.push({
        $: { name: 'subir_a_vault' },
        _: 'Subir a Vault',
      });
    }

    const existingLargo = config.modResults.resources.string.find(
      (s) => s.$.name === 'subir_a_vault_largo'
    );
    if (!existingLargo) {
      config.modResults.resources.string.push({
        $: { name: 'subir_a_vault_largo' },
        _: 'Subir a Vault Ingestor',
      });
    }

    return config;
  });
};

function withSharingShortcuts(config) {
  config = withShortcutsManifest(config);
  config = withShortcutsFiles(config);
  config = withShortcutsStrings(config);
  return config;
}

module.exports = withSharingShortcuts;
module.exports.buildShortcutsXml = buildShortcutsXml;
module.exports.addShortcutsMetaData = addShortcutsMetaData;
