"""
Script de despliegue para Raspberry Pi (vault_ingestor).
Uso mediante variables de entorno obligatorias:
  - VAULT_DEPLOY_HOST: Dirección IP o hostname de la Pi
  - VAULT_DEPLOY_USER: Usuario SSH
  - VAULT_DEPLOY_PASSWORD: Contraseña SSH
  - VAULT_DEPLOY_PORT: Puerto SSH opcional (por defecto 22)

Nota de seguridad: La contraseña antigua que estuvo hardcodeada en el repositorio
debe ser rotada inmediatamente ya que permanece en el historial de Git.
"""

import os
import sys


def deploy():
    host = os.getenv("VAULT_DEPLOY_HOST")
    user = os.getenv("VAULT_DEPLOY_USER")
    password = os.getenv("VAULT_DEPLOY_PASSWORD")
    port_str = os.getenv("VAULT_DEPLOY_PORT", "22")

    missing = [var for var, val in [
        ("VAULT_DEPLOY_HOST", host),
        ("VAULT_DEPLOY_USER", user),
        ("VAULT_DEPLOY_PASSWORD", password)
    ] if not val]

    if missing:
        print(f"Error: Faltan las siguientes variables de entorno obligatorias: {', '.join(missing)}")
        sys.exit(1)

    try:
        port = int(port_str)
        if not (1 <= port <= 65535):
            raise ValueError()
    except ValueError:
        print("Error: El puerto VAULT_DEPLOY_PORT debe ser un número entero válido entre 1 y 65535.")
        sys.exit(1)

    import paramiko  # solo hace falta para desplegar de verdad

    ssh = paramiko.SSHClient()
    ssh.load_system_host_keys()
    ssh.set_missing_host_key_policy(paramiko.RejectPolicy())

    sftp = None
    try:
        try:
            ssh.connect(host, port=port, username=user, password=password)
        except paramiko.SSHException as e:
            if "No host key for" in str(e) or "unknown host" in str(e).lower():
                print("Error: La clave de host no se encuentra en known_hosts. Verifique y añada la clave de la Pi a known_hosts antes de desplegar.")
            else:
                print(f"Error de conexión SSH: {e}")
            sys.exit(1)

        sftp = ssh.open_sftp()

        files_to_upload = [
            ("api/main.py", "api/main.py"),
            ("version_desktop/console_ui.py", "version_desktop/console_ui.py")
        ]

        find_cmd = "find ~ -maxdepth 3 -name vault_ingestor -type d | head -n 1"
        stdin, stdout, stderr = ssh.exec_command(find_cmd)
        proj_dir = stdout.read().decode().strip()

        if not proj_dir:
            fallback_cmd = ("find ~ -maxdepth 4 -name api -type d "
                        "| grep vault_ingestor | head -n 1")
            stdin, stdout, stderr = ssh.exec_command(fallback_cmd)
            api_path = stdout.read().decode().strip()
            if api_path:
                proj_dir = api_path.rsplit('/', 1)[0]

        if not proj_dir:
            print("Error: No se pudo localizar el directorio del proyecto vault_ingestor en la Pi.")
            sys.exit(1)

        for local_path, rel_remote_path in files_to_upload:
            if not os.path.exists(local_path):
                print(f"Aviso: Fichero local no encontrado {local_path}, omitiendo.")
                continue
            remote_path = f"{proj_dir}/{rel_remote_path}"
            remote_dir = remote_path.rsplit('/', 1)[0]
            ssh.exec_command(f"mkdir -p '{remote_dir}'")
            sftp.put(local_path, remote_path)
            print(f"Subido {local_path} -> {remote_path}")

        _, stdout, _ = ssh.exec_command("systemctl list-units --type=service | grep vault")
        service_output = stdout.read().decode().strip()

        if service_output:
            service_name = service_output.split()[0]
            print(f"Reiniciando servicio systemd: {service_name}")
            ssh.exec_command(f"sudo systemctl restart {service_name}")
        else:
            print("No se encontró servicio systemd para vault. Aplicando reinicio manual con pkill.")
            ssh.exec_command("pkill -f 'uvicorn api.main:app'")
            ssh.exec_command("pkill -f 'console_ui.py'")

        print("Despliegue completado con éxito.")

    except Exception as e:
        print(f"Error durante el despliegue: {e}")
        sys.exit(1)
    finally:
        if sftp:
            sftp.close()
        ssh.close()

if __name__ == "__main__":
    deploy()
