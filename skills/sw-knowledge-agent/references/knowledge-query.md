# KnowledgeQuery: 知识查询

## What Success Looks Like

Relevant knowledge is found and presented in context, helping make better decisions faster. Freshness-aware: stale/superseded knowledge is flagged or excluded so decisions are based on current information.

## Your Approach

### Query Types

| Query | When |
|-------|------|
| Pattern search | "Has this pattern been used before?" |
| Decision lookup | "What was decided about X?" |
| Lesson search | "What went wrong with similar approaches?" |
| API reference | "What's the existing API contract?" |

### Freshness-Aware Query

知识库会随时间推移而衰减。查询时应注意以下新鲜度规则：

| Status | Meaning | Query Behavior |
|--------|---------|---------------|
| `active` | Current and valid | Normal search results |
| `stale` | Confidence decayed due to age | Penalized in scoring (-3), flagged with marker |
| `deprecated` | No longer recommended | Penalized in scoring (-5), flagged with [D] |
| `superseded` | Replaced by a newer entry | Penalized in scoring (-10), flagged with [S]; exclude with `--exclude-superseded` |
| `expired` | Past its expiry date | Penalized in scoring (-10), flagged with [E]; exclude with `--exclude-expired` |

### Query Process

1. **Identify keywords** from current context.
2. **Query the project vault first**:
   ```bash
   python scripts/kb-query.py "<query>" --project-root {project_root} --json --max-results 10
   ```
   The command delegates to `graph-wiki query <query> --vault knowledge/base --json`.
   Its result is the primary runtime retrieval source.
3. **Fallback only inside the same vault**. If `graph-wiki` is unavailable or
   returns no candidates, `kb-query.py` uses fixed-string grep over compiled
   Markdown files in `knowledge/base`. It never searches CodeHistory, source
   repositories, or workflow state elsewhere under `knowledge/`.
4. **Inspect the retrieval mode**. `retrieval_mode=wiki-query` is the normal
   path; `retrieval_mode=grep` and `degraded=true` means semantic retrieval was
   unavailable or empty.
5. **Return with context** — present paths, snippets, source, and the fallback
   reason when degraded.

### Output Format

```markdown
## Knowledge Query Results

**Query:** {keywords}
**Freshness filter:** {active / no-expired / no-superseded / strict}

**Relevant Entries:**

### {Entry Title}
- **Type:** Pattern/Decision/Lesson/API
- **Status:** active / stale / deprecated / superseded / expired
- **Relevance:** {why relevant}
- **Summary:** {what it says}
- **Source:** {when/where from}
- **Link:** {file location}

### Usage Recommendation
{how to apply this knowledge}
{If status is not active: include warning about freshness concern}
```

### Freshness Warning Protocol

When a search result has non-active status:
- **stale**: "This entry's confidence has decayed to {eff_conf}/10. Consider reviewing for accuracy before applying."
- **deprecated**: "This entry is deprecated and no longer recommended. Seek current alternatives."
- **superseded**: "This entry has been superseded by {superseded_by}. Use the newer entry instead."
- **expired**: "This entry has expired. Do not apply without re-validation."

### Candidate Answers

Hits are **reference data, not decisions**. When a caller (for example
`sw-grill-docs`) needs a decision, a hit becomes a *candidate answer*:

```yaml
question: "订单金额校验发生在哪一层？"
candidate_answer: "结算服务在 API 层校验（knowledge/base/interfaces/order-validation.md）"
confidence: high | medium | low
evidence: ["knowledge/base/interfaces/order-validation.md"]
status: candidate            # 待用户确认，不是既成事实
```

The caller must present the candidate and ask for confirmation or correction;
it must not silently convert a hit into a requirement/design decision.

### Runtime Boundary

`sw-knowledge-agent` is a read-only retrieval facade. CodeHistory knowledge is
imported into the vault separately, after human calibration; it is not queried
at runtime. `kb-search.py` remains available for legacy maintenance and
migration only, and is not part of the runtime query fallback.
