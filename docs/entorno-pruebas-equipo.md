# Entorno de pruebas del equipo (adopción, tarea 28)

El equipo multiagente trabaja sobre este repositorio en mcserver sin
tocar la galería real ni desplegar. Reglas del entorno de pruebas:

- Clon en `repos/vault_ingestor`, rama `tarea/<id>-...` por tarea y
  PR hacia `main`; la fusión exige aprobación expresa de Francisco.
- Entorno Python aislado fuera del repo
  (`entornos/vault_ingestor/venv`, Python 3.14) solo con las
  dependencias del backend API. No se instalan en mcserver las de
  escritorio Windows (`pywebview`, `pystray`), bot de Telegram,
  agente Gemini ni `pycloudflared`: Android/escritorio solo se
  revisan en código, no se compilan aquí.
- Almacenamiento de prueba fuera del repo
  (`entornos/vault_ingestor/storage-pruebas`) y variables en
  `entornos/vault_ingestor/env-pruebas` (permisos 600, nunca en Git):
  `ENABLE_REMOTE_ACCESS=false`, `API_HOST=127.0.0.1`, `API_PORT=18001`
  y `STORAGE_DIR`/`META_LOG` apuntando al almacenamiento de prueba.
- Arranque de verificación, solo en local y con datos de prueba:

      set -a; . ../entornos/vault_ingestor/env-pruebas; set +a
      ../entornos/vault_ingestor/venv/bin/python -m uvicorn \
          api.main:app --host 127.0.0.1 --port 18001

  No usar `app.py` para pruebas: su bootstrap crea un `.env` con
  acceso remoto activado e intenta autoinstalar dependencias.
- Pruebas existentes:

      ../entornos/vault_ingestor/venv/bin/python -m pytest \
          test_metadata.py test_robustness.py test_updater.py -q

Verificado en la adopción (19-12-2026): backend en local con
`/api/system/status` correcto, emparejamiento por PIN, subida de una
imagen de prueba generada y listado en `/api/items`, todo dentro del
almacenamiento de prueba; 5 pruebas existentes en verde.
