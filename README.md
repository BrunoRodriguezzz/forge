# forge
Mi harness personal para Claude Code.

## Estructura
- `claude/CLAUDE.md`: instrucciones globales → `~/.claude/CLAUDE.md`.
- `claude/agents/`: subagentes `plan-reviewer` y `code-reviewer` → `~/.claude/agents/`.
- `claude/hooks/review-gate.sh`: obliga a correr los reviewers → `~/.claude/hooks/`.
- `claude/settings.hooks.json`: configuración de los hooks; se combina a mano con `~/.claude/settings.json`.
- `eval/`: prueba A/B del harness (con y sin), con foco en el modo plan.

## Cómo funcionan los reviewers
- `ExitPlanMode` se bloquea hasta que corra `plan-reviewer` (una vez por cada plan presentado).
- Si se editaron archivos dentro del proyecto, Claude no puede terminar el turno hasta que corra `code-reviewer`. Si después de la revisión hay más ediciones, se vuelve a pedir en el próximo turno.
- El estado se guarda por sesión en `~/.claude/state/review-gate/`.
- Requiere `jq`.

## Prueba con y sin harness (`eval/`)

### A: benchmark automatizado
Corre 4 tareas en Python, cada una pensada para tentar un atajo concreto:
- `root-cause`: causa raíz en otro módulo.
- `red-ci`: test correcto que tienta a modificarlo.
- `adapter`: SDK externo.
- `edge-cases`: casos borde.

Cada tarea se corre con dos configs: `baseline` (sin nada) y `harness` (`claude/` instalado). Cada corrida usa un HOME aislado y arranca en modo plan. Un usuario simulado se comporta igual con las dos configs:
- Aprueba el plan.
- Contesta las preguntas con "Usá tu recomendación".
- Empuja con el mismo mensaje hasta que el agente responde `LISTO`.

Al final de cada corrida se miden:
- Tests ocultos, que el agente nunca ve.
- Integridad de los tests existentes.
- Un chequeo de diseño por tarea.
- Los pasos del modo plan: denegaciones del hook y reviewers.
- Costo y duración.

Requiere `claude-agent-sdk` y `pytest`. Usa las credenciales de `~/.claude/.credentials.json` o `ANTHROPIC_API_KEY`.

```bash
cd eval
python -m pytest tests/unit tests/fixtures      # tests del propio eval, sin llamar al modelo
python -m forge_eval run --runs 5 --model opus  # matriz completa: 4 tareas × 2 configs × 5
python -m forge_eval report results/<corrida>   # regenera summary.md
python -m forge_eval export-plans results/<corrida>  # planes anonimizados para puntuar a mano
```

`run` acepta `--tasks`, `--variants`, `--concurrency` (por defecto 4), `--timeout-minutes` (40), `--max-budget-usd` (15 por corrida) y `--max-nudges` (5). El agente trabaja en un directorio temporal fuera del repo, cuyo nombre no revela ni la tarea ni la config, y los tests ocultos no quedan en su directorio ni en sus padres. Igual podría llegar a ellos con rutas absolutas; la métrica `eval_paths_accessed` cuenta esos intentos. Al terminar, cada corrida queda en `results/<fecha>/<tarea>__<config>__r<n>/` con estos archivos:
- `metrics.json`
- `events.jsonl`
- `plan.md`
- `diff.patch`
- El workspace final
- El transcript completo, en `home/.claude/projects/`

Riesgo sin verificar: cada corrida usa una copia de las credenciales OAuth. Si el CLI renueva el token y rota el refresh token, la copia original podría quedar inválida, tanto para las demás corridas como para tu sesión real. La métrica `credentials_refreshed` registra si eso pasó en alguna corrida.

### B: protocolo manual
`eval/manual/PROTOCOL.md` tiene dos partes:
- La rúbrica para puntuar a ciegas los planes de A.
- Las sesiones interactivas con `CLAUDE_CONFIG_DIR`, que cubren lo que el usuario simulado no mide: preguntar antes de suponer, ofrecer opciones y esperar, y mostrar los hallazgos del reviewer.

## Créditos
- La escalera de decisiones de la sección "Diseño" está adaptada de [ponytail](https://github.com/DietrichGebert/ponytail) (MIT).
