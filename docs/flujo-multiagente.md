# Flujo de trabajo multiagente (`vault_ingestor`)

Este documento define el ciclo de desarrollo del sistema multiagente
de Francisco para este repositorio.

## Normas

1. **Rama por tarea**
   - Todo trabajo se realiza en una rama `tarea/<id>-<descripción>`.
   - Nunca se hace commit ni push directo a `main`.

2. **Commits y pruebas**
   - Commits pequeños, con mensajes identificables.
   - Pruebas ejecutadas antes de solicitar revisión.

3. **Pull request y revisión**
   - Al finalizar, se abre una PR hacia `main`.
   - El agente Revisor la evalúa contra los criterios de aceptación
     y las pruebas ejecutadas.

4. **Fusión**
   - La fusión a `main` solo se realiza tras la revisión y
     exclusivamente con la aprobación expresa de Francisco.

5. **Credenciales**
   - Los tokens viven solo en el env del servidor.
   - Prohibido incluir credenciales en el repositorio o en el chat.
