# Instrucciones para construir el chatbot anfitrión (host_mcp_redes)

## Contexto del proyecto

Este es el Proyecto 1 del curso CC3067 Redes (UVG): implementar un chatbot en consola que actúe como **anfitrión (host)** del protocolo **Model Context Protocol (MCP)**. El chatbot debe conectarse a la API de Anthropic (Claude) y usar múltiples servidores MCP como herramientas.

Este documento especifica **exactamente** qué construir. Sigue esta estructura, estas decisiones de stack y estos requisitos funcionales — no improvises alternativas de arquitectura sin señalarlo primero.

## Stack técnico (ya decidido)

- **Lenguaje**: Python 3.10+
- **Gestor de entorno/paquetes**: `uv` (no usar `pip` ni `venv` directamente)
- **SDK del LLM**: `anthropic` (SDK oficial de Anthropic)
- **SDK de MCP**: `mcp` (SDK oficial de Model Context Protocol, cliente MCP con transporte stdio)
- **NO** se implementa JSON-RPC a mano — se usa el SDK de MCP para todo el intercambio de protocolo.

## Estructura de carpetas requerida

```
host_mcp_redes/
├── src/
│   ├── main.py          # entry point: loop del chatbot en consola
│   ├── llm_client.py    # wrapper del cliente de Anthropic (mensajes, tool_use, tool_result)
│   ├── mcp_client.py    # manejo de conexiones a servidores MCP (conectar, listar tools, invocar tools)
│   ├── config.py        # carga de mcp_config.json y variables de entorno
│   └── logger.py        # logging a consola (resumen legible) + archivo JSON lines
├── logs/
│   └── mcp_interactions.jsonl   # se genera en tiempo de ejecución, no se versiona
├── tests/
├── mcp_config.json       # declaración de servidores MCP a conectar
├── .env                  # ANTHROPIC_API_KEY (NO se sube a git)
├── .env.example          # plantilla sin valores reales
├── .gitignore
├── pyproject.toml        # dependencias gestionadas con uv
└── README.md             # en inglés, ver sección "README" más abajo
```

## Setup del entorno (a ejecutar primero)

1. `uv init` en la raíz del proyecto (si no está inicializado).
2. `uv venv` para crear el entorno virtual.
3. `uv add anthropic mcp python-dotenv`
4. Crear `.gitignore` que excluya al menos: `.env`, `__pycache__/`, `*.pyc`, `.venv/`, `logs/*.jsonl`, `.uv/`
5. Crear `.env.example` con:
   ```
   ANTHROPIC_API_KEY=your_api_key_here
   ```
6. El `.env` real ya existe localmente con la API key del usuario — NO lo crees ni lo sobrescribas, solo asegúrate de que esté en `.gitignore` y que el código lo cargue con `python-dotenv`.

## Formato de `mcp_config.json`

Declarar los servidores MCP en un archivo de configuración (similar a `claude_desktop_config.json`), para poder agregar servidores nuevos sin tocar código Python:

```json
{
  "mcpServers": {
    "filesystem": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/ruta/permitida"]
    },
    "git": {
      "command": "uvx",
      "args": ["mcp-server-git"]
    }
  }
}
```

- `mcp_client.py` debe leer este archivo, y para cada entrada: lanzar el proceso del servidor vía stdio transport del SDK `mcp`, inicializar la sesión, y llamar `list_tools()` para obtener las herramientas que expone.
- El diseño debe permitir agregar servidores adicionales simplemente añadiendo una entrada nueva a este JSON, sin cambios de código. Esto incluye, más adelante, el servidor MCP propio (`mcp_f1_strategy`, aún en desarrollo en otro repositorio) y los servidores de compañeros de clase (parte 6 del proyecto) — ninguno de estos debe requerir tocar el código Python del host, solo agregar su entrada aquí.

## Puente MCP ↔ Anthropic (parte central del proyecto)

Este es el componente más delicado:

1. Al iniciar, conectar a todos los servidores declarados en `mcp_config.json` y recolectar sus `tools` (cada una con `name`, `description`, `inputSchema`).
2. Convertir cada tool MCP al formato que espera el parámetro `tools` de la API de Anthropic (`name`, `description`, `input_schema`).
3. Mantener un mapeo `tool_name -> (servidor, sesión MCP)` para saber a qué servidor reenviar cada llamada.
4. En el loop de conversación: enviar el mensaje del usuario + historial + lista de tools a la API de Anthropic.
5. Si la respuesta contiene un bloque `tool_use`: extraer `name` e `input`, usar el mapeo para invocar la tool correspondiente en el servidor MCP correcto (`call_tool`), loguear la interacción (ver sección Logging), y devolver el resultado a Claude como `tool_result` en un nuevo turno.
6. Repetir hasta que la respuesta ya no contenga `tool_use`, y mostrar la respuesta final al usuario.

## Requisitos funcionales (mapeo a la rúbrica del proyecto)

### Funcionamiento general del chatbot
- **Conexión con la API de Anthropic**: el chatbot debe responder preguntas generales sin necesidad de tools.
- **Mantener contexto en la sesión**: mantener el historial completo de mensajes (`role`/`content`) en memoria durante la sesión, y enviarlo completo en cada llamada a la API, para que preguntas de seguimiento (ej. "¿en qué fecha nació?" tras preguntar por Alan Turing) se resuelvan correctamente.
- **Log de interacciones MCP**: ver sección Logging.

### Servidores MCP — primera parte
- Conectar el **Filesystem MCP server** oficial y el **Git MCP server** oficial vía `mcp_config.json`. Estos son los únicos dos servidores a integrar en esta etapa.
- Debe poder demostrarse un escenario real: pedirle al chatbot que cree un repositorio, cree un archivo README, lo agregue y haga commit — todo a través de las tools expuestas por estos servidores (no hardcodear estas acciones en Python).
- El servidor propio (`mcp_f1_strategy`) todavía no está construido y se desarrollará por separado en otro chat/repositorio. Cuando esté listo, se agregará al host añadiendo su entrada en `mcp_config.json` — el diseño actual del host no necesita cambios de código para soportarlo.

## Logging

- **Consola**: por cada llamada a una tool, imprimir una línea legible: timestamp, servidor, nombre de la tool, parámetros resumidos, y un resumen corto de la respuesta.
- **Archivo** `logs/mcp_interactions.jsonl`: una línea JSON por evento, con al menos:
  ```json
  {"timestamp": "...", "server": "filesystem", "tool": "write_file", "request": {...}, "response": {...}}
  ```
- Este archivo NO se versiona (está en `.gitignore`), pero debe generarse automáticamente en cada ejecución.

## README.md (en inglés — requisito del proyecto)

Debe incluir como mínimo:
- Descripción general del proyecto y su propósito
- Funcionalidades implementadas
- Requisitos previos (Python 3.10+, uv, Node.js, API key de Anthropic)
- Instrucciones de instalación paso a paso (`uv venv`, `uv add ...`, configurar `.env`)
- Cómo ejecutar el chatbot
- Cómo agregar un nuevo servidor MCP a `mcp_config.json`
- Ejemplo de uso / escenario de demostración

## Reglas para Claude Code

- No implementar JSON-RPC manualmente — usar siempre el SDK `mcp`.
- No hardcodear la API key ni los servidores MCP en el código Python — todo vía `.env` y `mcp_config.json`.
- Comentar el código en inglés siguiendo buenas prácticas de Python (docstrings, type hints donde aplique).
- Hacer commits incrementales y descriptivos a medida que se construye cada pieza (no un solo commit gigante) — esto es parte de la rúbrica de control de versiones.
- Si algo de esta especificación es ambiguo o requiere una decisión de diseño no cubierta aquí, preguntar antes de asumir.
