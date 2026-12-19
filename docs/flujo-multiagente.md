# Flujo de trabajo multiagente (`vault_ingestor`)

Este documento define el ciclo de desarrollo del sistema multiagente
de Francisco para este repositorio.

## Normas

1. **Rama por tarea**
   - Todo trabajo se realiza en una rama `tarea/<id>-<descripcion>`.
   - Nunca se hace commit ni push directo a `main`.

2. **Commits y pruebas**
   - Commits pequenos, con mensajes identificables.
   - Pruebas ejecutadas antes de solicitar revision.

3. **Pull request y revision**
   - Al finalizar, se abre una PR hacia `main`.
   - El agente Revisor la evalua contra los criterios de aceptacion
     y las pruebas ejecutadas.

4. **Fusion**
   - La fusion a `main` solo se realiza tras la revision y
     exclusivamente con la aprobacion expresa de Francisco.

5. **Credenciales**
   - Los tokens viven solo en el env del servidor.
   - Prohibido incluir credenciales en el repositorio o en el chat.
