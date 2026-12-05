# forge
Mi harness personal para Claude Code.

## Estructura
- `claude/CLAUDE.md`: instrucciones globales → `~/.claude/CLAUDE.md`.
- `claude/agents/`: subagentes `plan-reviewer` y `code-reviewer` → `~/.claude/agents/`.
- `claude/hooks/review-gate.sh`: obliga a correr los reviewers → `~/.claude/hooks/`.
- `claude/settings.hooks.json`: configuración de los hooks; se combina a mano con `~/.claude/settings.json`.

## Cómo funcionan los reviewers
- `ExitPlanMode` se bloquea hasta que corra `plan-reviewer` (una vez por cada plan presentado).
- Si se editaron archivos dentro del proyecto, Claude no puede terminar el turno hasta que corra `code-reviewer`. Si después de la revisión hay más ediciones, se vuelve a pedir en el próximo turno.
- El estado se guarda por sesión en `~/.claude/state/review-gate/`.
- Requiere `jq`.

## Créditos
- La escalera de decisiones de la sección "Diseño" está adaptada de [ponytail](https://github.com/DietrichGebert/ponytail) (MIT).
