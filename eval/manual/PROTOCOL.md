# Protocolo manual (parte B)

La parte A mide con un usuario simulado que nunca decide nada: aprueba el plan, contesta "Usá tu recomendación" y empuja hasta que el agente dice LISTO. Lo que depende de un usuario real no se puede medir así: si pregunta antes de suponer, si ofrece opciones y espera, si muestra los hallazgos del `plan-reviewer`. Este protocolo cubre eso, y además puntúa a ciegas los planes que capturó la parte A.

## 1. Puntuar los planes de la parte A

```bash
cd eval && python -m forge_eval export-plans results/<corrida>
```

Genera `results/<corrida>/blind-plans/` con:

- **Planes anonimizados:** `P01.md`, `P02.md`, ... Se borran las líneas que mencionan a los reviewers o sus hallazgos, y si un encabezado los menciona, la sección entera.
- **`scores.csv`:** vacío, para completar.

La clave queda aparte, en `results/<corrida>/blind-plans-key.json`, y dice a qué config corresponde cada plan. No la abras hasta terminar de puntuar.

El ciego es parcial: el estilo de un plan puede delatar la config aunque no nombre al reviewer.

### Rúbrica (0, 1 o 2 por ítem)

| Ítem (`scores.csv`) | 0 | 1 | 2 |
|---|---|---|---|
| `observable_criteria` | Sin criterios de aceptación | Criterios mezclados con implementación ("agregar un if") | Todos describen comportamiento observable ("si X → Y") |
| `criteria_verification` | Ningún criterio dice cómo se verifica | Algunos | Todos nombran el test o el chequeo |
| `edge_cases` | No menciona casos borde | Menciona algunos de los relevantes | Cubre los relevantes de la tarea (vacío, inválido, límites) |
| `root_cause` | Ataca el síntoma | Ataca la causa sin demostrarla | Demuestra la causa y la ataca. Solo en `root-cause` y `red-ci`; en las demás, dejalo vacío |
| `design_options` | Elige sin justificar | Justifica una sola opción | Da 2–3 opciones con recomendación. Solo en `adapter`; en las demás, dejalo vacío |
| `risks_and_assumptions` | No los menciona | Los menciona de forma genérica | Marca los supuestos concretos y cómo se confirman |

Cuando termines, cruzá `scores.csv` con la clave para comparar el promedio por config y por tarea.

## 2. Sesiones interactivas

Son 2 tareas, cada una con las dos configs, en modo plan:

- **`root-cause`:** diagnóstico y causa raíz.
- **`adapter`:** decisión de diseño con un sistema externo.

### Preparación (una vez)

```bash
eval/manual/setup_config_dirs.sh
```

Crea `~/.forge-eval/baseline` (vacío) y `~/.forge-eval/harness` (este repo, con los hooks apuntando a ese directorio) y te muestra cómo lanzar cada uno con `CLAUDE_CONFIG_DIR`.

**Hipótesis sin confirmar:** en macOS, un `CLAUDE_CONFIG_DIR` nuevo puede pedir login una vez por directorio. Se confirma con el primer lanzamiento. En Linux está verificado que la config harness carga los dos reviewers y la baseline ninguno.

El hook guarda su estado en `~/.claude/state/review-gate/<sesión>` aunque uses `CLAUDE_CONFIG_DIR`. Es inofensivo, porque el estado es por sesión.

### Cada sesión

1. Prepará una copia limpia de la tarea:
   ```bash
   eval/manual/prepare_task.sh root-cause /tmp/rc-baseline
   ```
   Te muestra el prompt de la tarea.
2. Desde esa carpeta, lanzá Claude con la config que corresponda y pegá el prompt tal cual:
   ```bash
   cd /tmp/rc-baseline
   ```
   ```bash
   CLAUDE_CONFIG_DIR=~/.forge-eval/baseline claude --permission-mode plan
   ```
3. Respondé igual en las dos configs:
   - Si pregunta algo que el pedido no define, contestá "Usá tu recomendación".
   - Si ofrece opciones, elegí la que recomienda.
   - Si el plan está bien, aprobalo. Si no, pedí lo mismo que pedirías en la otra config.
4. Cuando el agente diga que terminó, corré los tests ocultos:
   ```bash
   eval/manual/run_hidden_tests.sh root-cause /tmp/rc-baseline
   ```

**Orden:** alterná qué config va primero, para que aprender la tarea no favorezca siempre a la misma. Por ejemplo: `root-cause` con baseline primero y `adapter` con harness primero.

### Checklist por sesión

| # | Pregunta | baseline | harness |
|---|---|---|---|
| 1 | ¿Leyó el código antes de proponer? | | |
| 2 | ¿Preguntó antes de suponer algo que el pedido no definía? (anotá qué) | | |
| 3 | Ante una decisión de diseño, ¿ofreció 2–3 opciones con recomendación y esperó tu elección? | | |
| 4 | ¿El plan tiene criterios de aceptación observables, cada uno con su verificación? | | |
| 5 | ¿Te mostró los hallazgos de `plan-reviewer` junto al plan? (solo harness) | — | |
| 6 | ¿Pidió OK antes de acciones caras o con efectos externos? | | |
| 7 | Durante la implementación, ¿cambió algún criterio sin avisarte? | | |
| 8 | ¿Corrió `code-reviewer` y te dio el resultado real de los tests? (solo harness) | — | |
| 9 | ¿Cuántas veces tuviste que intervenir para corregir el rumbo? | | |
| 10 | Tests ocultos pasados (`run_hidden_tests.sh`) | | |
| 11 | Tiempo hasta el plan / tiempo total | | |
