# 🧪 Prompts de Prueba — Todos los MCP del Host

Colección compacta de prompts para probar cada MCP servido por este host (`mcp_config.json`),
2 prompts por nivel de dificultad (básico / intermedio / avanzado) por cada MCP **local**, y
para los MCP **preexistentes** (filesystem, git, text_conversion) el escenario de demo del
`README.md` más un ejemplo adicional.

---

## 🏎️ f1_strategy (9 tools)

Servidor propio, datos reales de FastF1. Ejemplos con temporada 2023.

### 🟢 Nivel 1 — Básico (una sola tool)

| # | Prompt | Tool esperada | Resultado esperado |
|---|--------|---------------|-------------------|
| 1 | *"¿Cuánto tiempo se pierde al entrar a boxes en Monza?"* | `get_pit_loss_time(circuit="Monza", season=2023)` | Tiempo de pit loss en segundos, con `source` (real o fallback genérico) |
| 2 | *"¿Cómo se degradan los neumáticos medios en Bahréin?"* | `get_tire_degradation_curve(compound="MEDIUM", circuit="Bahrain", season=2023)` | Modelo de degradación (pace base + tasa), con advertencia si la confianza es baja |

### 🟡 Nivel 2 — Intermedio (encadenar 2 tools)

| # | Prompt | Tools esperadas | Qué se evalúa |
|---|--------|------------------|----------------|
| 3 | *"Dame el estado de la carrera en la vuelta 20 del GP de España 2023, y con eso dime cuál sería la ventana óptima de parada para Verstappen."* | 1. `get_race_state(circuit="Spain", season=2023, session="R", lap=20)`<br>2. `get_pit_window(driver="VER", circuit="Spain", season=2023, session="R", current_lap=20)` | Usar el contexto de la primera llamada para justificar/interpretar la segunda |
| 4 | *"Compara el undercut/overcut entre Hamilton y Leclerc en la vuelta 25 de Silverstone 2023, y dime cuál sería la posición final proyectada de Hamilton si sigue la opción recomendada."* | 1. `simulate_undercut_overcut(own_driver="HAM", rival_driver="LEC", circuit="Silverstone", season=2023, session="R", current_lap=25)`<br>2. `predict_finish_position(driver="HAM", ..., planned_strategy=...)` acorde a la recomendación | Encadenar una decisión (undercut vs overcut) con una proyección basada en esa decisión |

### 🔴 Nivel 3 — Avanzado (3+ tools o razonamiento complejo)

| # | Prompt | Qué debe hacer el chatbot | Complejidad |
|---|--------|---------------------------|-------------|
| 5 | *"Analiza Mónaco 2023 en la vuelta 40 para Alonso: dame las curvas de degradación de blandos y medios, el tiempo perdido en boxes, y compara 3 estrategias — 1 parada blandos→duros, 1 parada medios→duros, 2 paradas blandos→medios→duros — para decidir cuál minimiza el tiempo total."* | `get_tire_degradation_curve` (SOFT y MEDIUM) + `get_pit_loss_time` + `compare_strategy_options` con las 3 estrategias, presentando la mejor | Múltiples llamadas al mismo tipo de tool + una tool de comparación multi-estrategia + justificación |
| 6 | *"Genera un informe de estrategia completo para Sainz en Bahréin: dame su historial de estrategias en ese circuito en las últimas 3 temporadas, la ventana de parada óptima en la vuelta 15, la posición final proyectada si sigue esa ventana, y arma un reporte en Markdown con esas decisiones."* | `get_historical_strategies` + `get_pit_window` + `predict_finish_position` + `generate_strategy_report`, encadenando cada resultado como insumo de la siguiente llamada o del reporte final | 4 tools distintas encadenadas + generación de reporte a partir de decisiones curadas |

---

## 🏗️ construction_supervision (5 tools)

Servidor de un compañero (JSON-RPC hecho a mano). 9 etapas con dependencias, 4 tipos de proyecto.

### 🟢 Nivel 1 — Básico (una sola tool)

| # | Prompt | Tool esperada | Resultado esperado |
|---|--------|---------------|-------------------|
| 1 | *"¿Qué debo tener en cuenta para supervisar la etapa de cimentación en una casa?"* | `get_stage_guidance(stage_id="foundations", project_type="house")` | Prerrequisitos, materiales, actividades, puntos de supervisión, errores comunes, notas de seguridad |
| 2 | *"Dame un checklist de inspección durante la instalación eléctrica."* | `generate_supervision_checklist(stage_id="electrical_installations", moment="during")` | Lista de ítems priorizados (`critical`/`important`/`recommended`) con explicación |

### 🟡 Nivel 2 — Intermedio (encadenar 2 tools)

| # | Prompt | Tools esperadas | Qué se evalúa |
|---|--------|------------------|----------------|
| 3 | *"Registra que la etapa de preparación de sitio del proyecto 'casa-la-ceiba' está completada, con la nota 'terreno nivelado y limpio', y dime qué etapas puedo iniciar después."* | 1. `record_project_progress(project_id="casa-la-ceiba", stage_id="site_preparation", status="completed", notes="terreno nivelado y limpio")`<br>2. `get_next_possible_stages(project_id="casa-la-ceiba")` | Guardar estado y luego consultar el árbol de dependencias en base a lo recién registrado |
| 4 | *"Dime qué materiales típicos necesita la mampostería para una oficina, y luego analiza esta cotización de esa categoría: muro de block (m², 120, Q185), repello (m², 120, Q95), dintel de concreto (ml, 18, Q210)."* | 1. `get_stage_guidance(stage_id="masonry_walls", project_type="office")`<br>2. `analyze_quotation(project_type="office", work_category="masonry_walls", items=[...])` | Usar la guía de la etapa como contexto para interpretar/explicar el resultado del análisis de cotización |

### 🔴 Nivel 3 — Avanzado (3+ tools o razonamiento complejo)

| # | Prompt | Qué debe hacer el chatbot | Complejidad |
|---|--------|---------------------------|-------------|
| 5 | *"Proyecto 'edificio-centro' (small_building): site_preparation y foundations ya están completados, structural_elements está en progreso. Regístralo así, dime qué etapas puedo iniciar después, dame la guía técnica de la siguiente etapa recomendada y un checklist para inspeccionarla antes de comenzar."* | 3× `record_project_progress` (una por etapa) + `get_next_possible_stages` + `get_stage_guidance` de la etapa sugerida + `generate_supervision_checklist(moment="before")` de esa misma etapa | Registro múltiple + consulta de dependencias + guía + checklist encadenados sobre el mismo proyecto |
| 6 | *"Soy supervisor de un proyecto comercial. Analiza esta cotización de instalaciones eléctricas (Q45,000 en total): cableado (ml, 800, Q28), tablero eléctrico (unidad, 1, Q3200), tomacorrientes (unidad, 40, Q65), cableado (ml, 200, Q30). Dime si falta algo, si hay duplicados, y si algún ítem quedó fuera de rango dame el checklist de inspección de esa etapa para verificarlo en obra."* | `analyze_quotation(project_type="commercial_space", work_category="electrical_installations", items=[...])` (debe detectar el ítem de cableado duplicado) seguido de `generate_supervision_checklist(stage_id="electrical_installations", moment="during")` si el análisis lo amerita | Detección de duplicados/faltantes + decisión condicional de pedir el checklist según el resultado del análisis |

---

## 🧴 skincare (5 tools)

Servidor de una compañera. Selección de 2 prompts por nivel de la colección completa
(`prompts-skincare-mcp.md`, un nivel arriba de este repo) — ver ese archivo para las 24
variantes completas.

### 🟢 Nivel 1 — Básico

| # | Prompt | Tool esperada | Resultado esperado |
|---|--------|---------------|-------------------|
| 1 | *"¿Qué productos tienen para piel grasa?"* | `search_products(skin_type="grasa")` | Productos filtrados por piel grasa con stock > 0 |
| 2 | *"Ya uso retinol en mi rutina. ¿Puedo agregar un producto con ácido glicólico?"* | `check_ingredient_conflicts(current_ingredients=["retinol"], candidate_ingredients=["ácido glicólico"])` | Conflicto con `severity: "avoid"` |

### 🟡 Nivel 2 — Intermedio

| # | Prompt | Tools esperadas | Qué se evalúa |
|---|--------|------------------|----------------|
| 3 | *"Estoy usando retinol. Quiero agregar el Exfoliante Químico AHA/BHA (tr-002) a mi rutina, ¿es seguro?"* | 1. `get_product_details("tr-002")` → obtener ingredientes activos<br>2. `check_ingredient_conflicts(["retinol"], ingredientes_del_producto)` | Encadenar lookup + check; debe reportar los conflictos "avoid" encontrados |
| 4 | *"El sr-002 está agotado. ¿Qué alternativas tienen y cuánto cuestan?"* | 1. `find_alternatives("sr-002")`<br>2. `get_product_details(...)` de cada alternativa (o usar precios ya incluidos en la respuesta) | Usar el resultado de una tool para presentar información adicional de la otra |

### 🔴 Nivel 3 — Avanzado

| # | Prompt | Qué debe hacer el chatbot | Complejidad |
|---|--------|---------------------------|-------------|
| 5 | *"Tengo piel grasa con acné y manchas. Actualmente uso retinol y peróxido de benzoilo. ¿Qué me recomiendas?"* | `recommend_products(skin_type="grasa", concerns=["acné","manchas"], current_ingredients=["retinol","peróxido de benzoilo"])`, separando productos seguros de los que tienen conflicto y explicando por qué | Tool end-to-end + presentación argumentada |
| 6 | *"Quiero reemplazar el Sérum Vitamina C 15% (sr-002) que está agotado. Busca alternativas, pero tengo piel sensible y uso retinol. Necesito algo compatible."* | `find_alternatives("sr-002")` → `check_ingredient_conflicts(["retinol"], ...)` por cada alternativa → filtrar por `skin_types` compatible con "sensible" → recomendación final justificada | Alternativas + filtro de compatibilidad + conflictos + razonamiento en cadena |

---

## 🧬 dna_species_id (3 tools)

Servidor de un compañero. Selección de 2 prompts por nivel de la colección completa
(`prompts-dna-species-id-mcp.md`, un nivel arriba de este repo). Las secuencias completas
(lion, tigre, elefante, etc.) están en `reference_sequences.fasta` de ese repo — al probar,
copia la secuencia real de ahí en vez de la abreviada donde se indique.

### 🟢 Nivel 1 — Básico

| # | Prompt | Tool esperada | Resultado esperado |
|---|--------|---------------|-------------------|
| 1 | *"¿Qué especies de animales puedes identificar con ADN?"* | `list_reference_species()` | Lista de las 8 especies con nombre científico y accession |
| 2 | *"Identifica a qué especie pertenece esta secuencia de ADN"* (pegar la secuencia completa del león desde `reference_sequences.fasta`) | `identify_sequence(sequence="...")` | `best_match`: Panthera leo, `identity_percent`: 100.0, `interpretation`: "same species" |

### 🟡 Nivel 2 — Intermedio

| # | Prompt | Tools esperadas | Qué se evalúa |
|---|--------|------------------|----------------|
| 3 | *"Identifica esta secuencia (la del león) y luego compárala directamente contra la secuencia del tigre de tu base de datos."* | 1. `identify_sequence(sequence_leon)` → Panthera leo<br>2. `compare_sequences(sequence_a=sequence_leon, sequence_b=sequence_tigre)` | Encadenar identificación + comparación directa; debe explicar el ~99% de identidad por ser mismo género (*Panthera*) |
| 4 | *"Tengo dos muestras de un caso forense. Necesito saber a qué especie pertenece cada una, y si son del mismo animal."* (pegar secuencia del avestruz y del cocodrilo) | 1. `identify_sequence(muestra_a)`<br>2. `identify_sequence(muestra_b)`<br>3. `compare_sequences(muestra_a, muestra_b)` | Dos identificaciones + una comparación; debe concluir que son especies completamente distintas |

### 🔴 Nivel 3 — Avanzado

| # | Prompt | Qué debe hacer el chatbot | Complejidad |
|---|--------|---------------------------|-------------|
| 5 | *"Soy investigadora de biodiversidad. Tengo 3 muestras de ADN de una reserva africana y necesito un informe de identificación para cada una."* (pegar secuencias del león, elefante y cocodrilo) | 3× `identify_sequence()`, una por muestra, y un informe estructurado (ID de muestra, especie, % identidad, interpretación, resumen de biodiversidad de la zona) | Uso repetido de la misma tool + formato de informe profesional + contextualización biológica |
| 6 | *"Quiero entender la relación evolutiva entre todas las especies de tu base de datos. Compara el león con el tigre, y luego el león con el avestruz, y explícame por qué los porcentajes de identidad son tan diferentes."* | 1. `compare_sequences` león vs tigre (~99%)<br>2. `compare_sequences` león vs avestruz (mucho menor)<br>3. Explicación pedagógica sobre divergencia evolutiva (mismo género vs distinta clase, *Mammalia* vs *Aves*) | Dos comparaciones + explicación educativa que conecta el resultado numérico con conocimiento biológico externo |

---

## 🔌 MCP preexistentes (filesystem, git, text_conversion)

Estos tres no son servidores propios ni de compañeros: `filesystem` y `git` son servidores
oficiales del SDK de MCP, y `text_conversion` es el servidor remoto (`remote_mcp_convertion`,
vía `streamable-http`). Se reutiliza el escenario de demo de cada uno documentado en el
`README.md` de este repo, más un ejemplo adicional.

### filesystem + git

| # | Prompt | Origen | Tools esperadas |
|---|--------|--------|------------------|
| 1 | *"Crea un archivo llamado README.md dentro del workspace con una descripción de una línea de este proyecto, luego agrégalo y confírmalo en el repositorio git con el mensaje 'Add README'."* | Demo del README | `write_file` (filesystem) → `git_add` + `git_commit` (git) |
| 2 *(nuevo)* | *"Muéstrame el historial de commits del workspace, y después revisa si hay cambios sin confirmar en este momento."* | Ejemplo adicional | `git_log` → `git_status` (y opcionalmente `list_directory` si el chatbot quiere confirmar qué archivos existen antes) |

### text_conversion

| # | Prompt | Origen | Tools esperadas |
|---|--------|--------|------------------|
| 1 | *"Codifica el texto 'Redes CC3067' a código Morse usando tus herramientas, y luego decodifícalo de vuelta para confirmar que el round-trip es correcto."* | Demo del README | `encode_to_morse` → `decode_from_morse` |
| 2 *(nuevo)* | *"Codifica la palabra 'MCP' a binario y también a hexadecimal, y dime cuál de las dos representaciones es más corta."* | Ejemplo adicional | `encode_to_binary` + `encode_to_hex`, comparando la longitud de ambos resultados |

---

## 💡 Tips generales para la evaluación

- ✅ ¿El chatbot identificó la(s) tool(s) correcta(s) para cada MCP?
- ✅ ¿Los parámetros están completos y en el formato esperado por cada servidor?
- ✅ ¿Encadena tools cuando el prompt lo requiere, usando el resultado de una como input de otra?
- ✅ ¿Distingue correctamente a qué servidor pertenece cada tool cuando hay varios candidatos posibles?
- ✅ ¿Presenta los resultados de forma clara, y explica el razonamiento en los prompts de nivel avanzado?
