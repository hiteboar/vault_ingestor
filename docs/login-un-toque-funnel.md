# Guía de Activación: Tailscale Funnel para `vault_ingestor`

Esta guía detalla los pasos para exponer el backend de `vault_ingestor` mediante Tailscale Funnel desde la Raspberry Pi (`vault-storage`, usuario `hiteboar`). **Esta operación requiere aprobación expresa de Francisco antes de activarse.**

## 1. Requisitos Previos
Antes de ejecutar los comandos en `vault-storage`, asegúrate de que el nodo cumple con la configuración de red:
*   **MagicDNS:** Activado en el panel de control de Tailscale.
*   **HTTPS:** Activado en el panel de control (`DNS -> HTTPS Certificates`).
*   **ACLs:** El nodo `vault-storage` debe tener permiso para usar Funnel. Verifica que tu política de ACL permita `funnel` para el nodo `vault-storage`.

## 2. Localizar el Servicio, el Puerto y la Ruta del Proyecto
En la Raspberry Pi (`vault-storage`), localiza primero el nombre del servicio, la ruta real del proyecto (sin asumir rutas) y el puerto en escucha:
```bash
# Opción A: inspeccionar la unidad systemd del servicio
systemctl list-units --type=service | grep -i vault
systemctl cat <nombre-servicio-vault>

# Opción B: inspeccionar el proceso activo y su directorio de trabajo
ps aux | grep -i -E "vault|uvicorn|python"

# Comprobar el puerto en uso
sudo ss -tulpn | grep python
```
*Asumiremos el puerto `8000` para los comandos siguientes. Si el puerto real es distinto, sustitúyelo.*

## 3. Activación y Configuración (en orden)

### Paso A: Activar Tailscale Funnel en segundo plano persistente
La sintaxis actual es `tailscale funnel [--bg] <puerto>`. Activa Funnel primero para confirmar la URL pública exacta:
```bash
sudo tailscale funnel --bg 8000
```

### Paso B: Consultar el estado y la URL pública
```bash
tailscale funnel status
```
La URL pública estable será:
```text
https://vault-storage.<tailnet>.ts.net
```
*(Sustituye `<tailnet>` por el dominio real de tu tailnet que muestre `tailscale funnel status` o `tailscale status`.)*

### Paso C: Fijar `PUBLIC_URL` en el `.env` del proyecto en la Pi
Con la ruta del proyecto localizada en el paso 2 (`WorkingDirectory` en `systemctl cat` o el directorio del proceso en `ps`), edita el archivo `.env` de ese directorio en `vault-storage` y establece `PUBLIC_URL` con la URL obtenida:
```bash
nano <ruta-del-proyecto-en-la-pi>/.env
```
```dotenv
PUBLIC_URL=https://vault-storage.<tailnet>.ts.net
```

### Paso D: Reiniciar `vault_ingestor`
Aplica la nueva variable de entorno reiniciando el servicio (sustituye `<nombre-servicio-vault>` por el nombre real de la unidad):
```bash
sudo systemctl restart <nombre-servicio-vault>
```

## 4. Verificación
Ejecuta estas comprobaciones desde fuera de la tailnet (o usando la URL pública HTTPS):

1.  **Salud pública (`GET /api/health`):** debe responder `200 OK` con `{"status":"ok"}`.
    ```bash
    curl -i https://vault-storage.<tailnet>.ts.net/api/health
    ```
2.  **Protección de endpoints (`GET /api/items` sin token):** debe responder `401 Unauthorized`.
    ```bash
    curl -i https://vault-storage.<tailnet>.ts.net/api/items
    ```
3.  **Invitación de prueba:** genera una invitación de prueba desde la app admin y comprueba que el enlace generado apunta a `https://vault-storage.<tailnet>.ts.net`.

## 5. Desactivación
Para cerrar el túnel HTTPS de Funnel y volver a modo privado:
```bash
sudo tailscale funnel --https=443 off
tailscale funnel status
```

## 6. Notas de Seguridad
*   **Aprobación:** No activar ni modificar Funnel sin aprobación expresa de Francisco.
*   **Acceso:** El login es permanente hasta que el token sea revocado.
*   **Invitaciones:** Las invitaciones son de un solo uso.
*   **Alcance:** No exponer otros puertos bajo ninguna circunstancia.
*   **Restricción:** La aplicación de gestión multiagente **NUNCA** debe ser expuesta mediante Funnel.
*   **Filtro:** Verifica que el middleware de autenticación esté activo: `POST /api/auth/exchange`, `POST /api/auth/verify` y `GET /api/health` son los únicos endpoints permitidos sin token.