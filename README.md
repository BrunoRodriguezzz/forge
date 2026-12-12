# forge
Mi harness personal para Claude Code.

## Estructura
- `claude/CLAUDE.md`: instrucciones globales → `~/.claude/CLAUDE.md`.
- `claude/agents/`: subagentes `plan-reviewer` y `code-reviewer` → `~/.claude/agents/`.
- `claude/hooks/review-gate.sh`: obliga a correr los reviewers → `~/.claude/hooks/`.
- `claude/hooks/quality-gate.py`: corre los chequeos deterministas sobre lo que edita Claude → `~/.claude/hooks/`.
- `claude/rules/semgrep/`: reglas de semgrep propias que aplican en cualquier proyecto → `~/.claude/rules/semgrep/`.
- `claude/skills/`: skills a pedido → `~/.claude/skills/`:
  - `/forge-review [commit|rama|rango|PR]`: revisa un cambio con `code-reviewer`, con los mismos criterios que la revisión que piden los hooks.
  - `/forge-audit [carpeta]`: audita todo el repo o una carpeta y lista qué hallazgos podrían pasar a reglas de semgrep.
  - `/forge-debt`: arma el listado de comentarios `shortcut:` a partir del código, así nunca queda desactualizado.
- `claude/settings.json`: hooks y permisos; se combina a mano con `~/.claude/settings.json`.
- `claude/tests/`: tests de los hooks (`python -m pytest claude/tests`; necesitan semgrep, ruff y jq).
- `eval/`: prueba A/B del harness (con y sin), con foco en el modo plan.

## Cómo funcionan los reviewers
- `ExitPlanMode` se bloquea hasta que corra `plan-reviewer` (una vez por cada plan presentado).
- Las líneas editadas dentro del proyecto se van sumando desde la última revisión. Si superan las 10, Claude no puede terminar el turno hasta que corra `code-reviewer`. Si no, no se pide y te avisa cuántas líneas quedaron sin revisar; los chequeos deterministas y los tests las siguen cubriendo. Así un cambio chico, o aplicar los hallazgos de una revisión, no dispara otra.
- También cuentan las líneas que cambia un comando de Bash (`sed`, un heredoc, un script), si el proyecto es un repo de git: se comparan los archivos antes y después de cada comando. Hacer commit o stage no cuenta como cambio. Fuera de git, los cambios por Bash no se ven.
- Si Claude intenta terminar sin correr `code-reviewer`, se le vuelve a pedir, aunque otro hook ya haya bloqueado en ese turno. Después de 3 pedidos se rinde y te avisa cuántas líneas quedaron sin revisar.
- Los dos reviewers corren con Sonnet.
- El estado se guarda por sesión en `~/.claude/state/review-gate/`.
- Requiere `jq`.

## Permisos
`claude/settings.json` define permisos que aplican aunque el agente decida otra cosa:
- **Prohibido (`deny`):** leer secretos (`.env`, `.env.local`, `.env.production`, `*.pem`, `~/.ssh`, `~/.aws`) y hacer force push. `.env.example` se puede leer.
- **Pregunta antes (`ask`):** `git push`, `git reset --hard`, `git clean`, `rm -r`, instalar dependencias (pip, uv, poetry, npm, pnpm, yarn), `terraform apply` y `kubectl`.

Las reglas de Bash comparan el comienzo del comando, así que no cubren todas las variantes: `git push origin main --force` o `cat .env` no están bloqueados. Son una red, no una garantía.

## Chequeos deterministas
`quality-gate.py` corre en cada edición y al terminar el turno:
- **semgrep** con las reglas globales (`~/.claude/rules/semgrep/`) y las del proyecto (`.semgrep/` o `.semgrep.yml`).
- **ruff** si el proyecto lo configura (`[tool.ruff]` en `pyproject.toml`, `ruff.toml` o `.ruff.toml`).
- **eslint** si el proyecto lo tiene instalado en `node_modules/.bin` y configurado.

Solo cuentan los hallazgos que introdujo la sesión: cada archivo se compara con su contenido antes de la primera edición, así que la deuda existente no bloquea. Mover código tampoco cuenta como hallazgo nuevo.

Los archivos que cambia un comando de Bash se tratan igual que los editados, si el proyecto es un repo de git. Antes de cada comando se guarda cómo estaban los archivos con cambios sin commitear; los que no tenían cambios se comparan con el commit del que partió el comando. Los archivos de más de 1 MB que cambia un comando no se siguen.
- Después de cada edición o comando de Bash, Claude ve los hallazgos nuevos de los archivos que cambió.
- Al terminar el turno, si quedan hallazgos nuevos, no lo deja terminar. Después de 3 intentos se rinde y te los muestra a vos.
- Si falta una herramienta (por ejemplo, semgrep no está instalado), te avisa una vez por sesión y sigue.

### Tests rápidos del proyecto
Si el proyecto declara su comando de tests rápidos en `.forge.toml`, se corre antes de terminar cualquier turno que haya editado código, y si falla no deja terminar:

```toml
[checks]
tests = "python -m pytest -q tests/unit"
```

- Solo se vuelve a correr si cambiaron los archivos desde la última vez que pasó.
- Tiene un límite de 5 minutos: tiene que ser la suite rápida, no la completa.
- Si los tests ya fallaban antes de la sesión, el agente tiene que avisarte en vez de arreglar código que no le corresponde. Después de 3 intentos se rinde y te muestra el fallo.

Requiere `python3` (3.11 o más nuevo) y `semgrep` (`pip install semgrep`). ruff y eslint son opcionales y se usan solo donde el proyecto los configura.

### Cómo sumar una regla
Cuando un error se repite, se convierte en regla en vez de en instrucción:
- **Del proyecto** → `.semgrep/<tema>.yml` en el repo. Por ejemplo, que solo el adapter importe el SDK:
  ```yaml
  rules:
    - id: sdk-only-in-adapter
      message: Only notifications.py talks to smsgateway; use the adapter.
      severity: ERROR
      languages: [python]
      paths:
        exclude: ["/notifications.py"]
      pattern-either:
        - pattern: import smsgateway
        - pattern: from smsgateway import $X
  ```
- **De cualquier proyecto** → `claude/rules/semgrep/forge.yml` en este repo. Hoy tiene tres: errores silenciados, tests salteados y comentarios `shortcut:` que no dicen su límite y cuándo revisarlo.

Para probar una regla: `semgrep scan --metrics=off --config <regla> <archivo>`.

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

Requiere `claude-agent-sdk` y `pytest`, y `semgrep` para que la config `harness` corra sus chequeos (sin semgrep solo avisa). Usa las credenciales de `~/.claude/.credentials.json` o `ANTHROPIC_API_KEY`.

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
- Varias prácticas de `CLAUDE.md`, de los reviewers y las tres skills están adaptadas de [ponytail](https://github.com/DietrichGebert/ponytail) (MIT). El detalle y la licencia están en `NOTICE.md`.
