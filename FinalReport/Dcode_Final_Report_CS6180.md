**Northeastern University, Khoury College of Computer Science**

**CS 6180 Foundation of Generative AI**

**Final Project Report**

**Dcode: A Structure-Aware Code Understanding System with Programmatically Verified Citations**

**Authors**

Ziqi Yang, Yuxin Liang, Yufan Li

**Project Git Repository**

<https://github.com/Odiethebest/Dcode>

This report documents Dcode, a retrieval-augmented code understanding system that indexes a Python repository, answers natural-language questions about it through a bounded tool-using agent, and verifies every citation against the index before a user is allowed to see it. The project's central hypothesis, which states that structure-aware retrieval over a call graph outperforms flat vector retrieval-augmented generation, was pre-registered with an executable pass criterion and is recorded here as **unsupported**, with three of its four required comparisons clearing and one missing. The more informative result came from an ablation arm we added ourselves, which separated the contribution of the call graph from the contribution of the agent's multi-step evidence gathering and found the latter to be roughly six times larger on architecture-level questions. The remainder of this document follows the six-section structure prescribed by the course final project template.

# **1 Objectives and Introduction**

## **1.1 Capability, Domain, and Objective**

Dcode is a retrieval-augmented generation capability built over a structured index of a software repository rather than over a flat text corpus. The system accepts a Git repository URL, builds an index consisting of syntax-bounded code chunks, a symbol table, and a best-effort static call graph, and then accepts natural-language questions about that repository. It answers through a bounded agent that plans tool calls, gathers evidence across multiple retrieval and graph lookups, and synthesizes a prose answer in which every citation has been checked for existence against the index. The domain is program comprehension: the recurring engineering task of understanding an unfamiliar codebase well enough to change it safely.

The concrete engineering objectives were threefold. First, build a retrieval stack over source code that fuses lexical and semantic signals and adds a third signal, call-graph structure, that a text-only retriever cannot represent. Second, constrain the generative layer so that its factual claims about the codebase are machine-checkable rather than merely plausible: the model may cite only evidence identifiers the server issued for that specific request, and any citation that fails verification is stripped from the delivered answer text. Third, and most importantly for this course, build an evaluation harness capable of answering not just "is the system better" but "which component made it better," which required a pre-registered decision rule and a dedicated ablation arm.

## **1.2 Motivation and Impact**

The default retrieval-augmented pattern treats a corpus as an unordered bag of passages whose only relationships are semantic similarity and lexical overlap. Source code violates that assumption in a specific and consequential way: the most important relationships in a codebase are reference relationships, which matter more here than similarity. The function that answers "what happens when a redirect is followed" is frequently not textually similar to the query, and is frequently not in the same file as the function that appears most similar. It is reachable, however, along a call edge. This is the intuition the project set out to test.

The second motivation concerns reliability. A language model answering questions about code produces file.py:42 references that look identical whether or not that location exists. The failure is invisible from a screenshot, and it is precisely the failure that erodes a developer's willingness to use such a system at all: a citation that turns out to be fabricated costs more trust than a wrong answer costs, because it makes every other citation suspect. Dcode's contribution here is to treat each citation as a checked assertion. The main benefit is auditability, which is a different and in our view more valuable property.

## **1.3 Challenges in the State of the Art**

Four challenges motivated the specific design decisions documented in Section 3. First, code has a vocabulary mismatch problem in both directions: a semantic retriever misses exact-match identifiers such as library names and rare method names, while a lexical retriever misses the topic-level generalization that lets parse_url and normalize_uri be recognized as related. Second, structural evidence and semantic evidence are not directly comparable. A retrieval hit arrives carrying source text; a call-graph hit arrives carrying only a file path and a line number. Concatenating both into a prompt and letting a relevance model choose between them mostly measures the availability of readable text instead of relevance, a measurement artifact rather than a model preference. Third, verifying a generative system's citations requires that the citation namespace be owned by the server, because a model permitted to invent its own reference format can always produce a well-formed reference to nothing. Fourth, and least discussed in the literature, an ablation over a generative system is only causally interpretable if the ablated arms differ in exactly one respect; any additional stochastic difference between arms, including a language-model planner choosing different tools on different runs, makes the difference uninterpretable.

## **1.4 Particular Contribution**

This work contributes a complete deployed system together with an evaluation methodology, alongside an evaluation methodology. Within that scope the specific contributions are: (i) a three-signal retrieval stack combining application-layer Okapi BM25, a pgvector dense index over code embeddings, and a static call graph, fused by weighted Reciprocal Rank Fusion and reranked by a cross-encoder; (ii) an evidence-assembly stage that hydrates call-graph results with their source text before ranking, so that structural and semantic evidence compete on one relevance scale, with the ranking features deliberately excluding evidence origin and graph distance; (iii) a citation protocol in which the model may cite only server-issued request-local evidence identifiers, with unverified citations redacted from the answer body and the groundedness score computed *before* redaction; (iv) a four-state turn model in the client that distinguishes an answer whose verification ran and passed from one whose verification never ran at all; and (v) a five-arm baseline ladder with a pre-registered conjunctive decision rule and a diagnostic ablation arm that isolates the call graph's contribution from the agent loop's, which is excluded from the decision rule in code so that it cannot retroactively change the verdict.

## **1.5 Document Outline**

The remainder of this document follows the prescribed template. Section 2 reviews the background on retrieval-augmented generation, hybrid retrieval, cross-encoder reranking, structure-aware code representation, tool-using agents, attribution, and the evaluation of generative systems, and positions Dcode against that prior work. Section 3 presents the approach and implementation, covering the indexing pipeline, chunking, call-edge extraction, retrieval and fusion, the agent loop, evidence assembly, citation verification, the streaming protocol, and deployment. Section 4 describes the corpus, its preprocessing, and the frozen question set. Section 5 reports the evaluation under Recall@5, Mean Reciprocal Rank, and nDCG@5, gives the pre-registered verdict, presents the ablation, and analyzes variance and threats to validity. Section 6 concludes.

# **2 Background and Related Work**

## **2.1 Retrieval-Augmented Generation**

Retrieval-augmented generation conditions a language model's output on evidence retrieved from an external corpus using evidence retrieved from an external corpus in addition to parametric knowledge [\[3\]](#ref_3). The pattern has become the default posture for factual tasks because it reduces hallucination, permits corpus updates without retraining, and exposes citation points back to the user. Dcode adopts this posture but tightens it in one respect: retrieval is not merely an input to generation, it is also the *verification substrate*. The same index that supplies evidence is queried again after generation to decide whether each of the model's citations refers to something that exists. Retrieval in Dcode is therefore load-bearing twice, once before the model speaks and once after.

## **2.2 Hybrid Retrieval and Rank Fusion**

Classical lexical retrieval scores documents through a term-frequency saturation function with document-length normalization, of which Okapi BM25 [\[1\]](#ref_1) remains the canonical form and a persistently strong baseline. Dense retrieval projects queries and documents into a shared embedding space through a bi-encoder [\[15\]](#ref_15) and recovers candidates by approximate nearest-neighbor search, for which Hierarchical Navigable Small World graphs [\[10\]](#ref_10) are the standard index structure and the one exposed by the pgvector extension we use. Combining the two requires a fusion rule. Score-level fusion demands that the two score distributions be commensurable, which they are not: BM25 scores are unbounded and heavy-tailed with corpus-dependent inverse document frequency, while cosine similarities are bounded and concentrated. Reciprocal Rank Fusion [\[2\]](#ref_2) sidesteps the problem by combining ranks rather than scores, which is the only quantity comparable across two rankers without assuming a distributional form. Dcode uses weighted RRF with the standard constant of sixty and a two-to-one weighting in favor of the dense signal.

## **2.3 Cross-Encoder Reranking**

Bi-encoders are efficient because document representations can be precomputed offline, but they cannot model fine-grained query-document interaction. A cross-encoder jointly encodes the concatenation of query and candidate through one transformer stack and produces a relevance score informed by full token-level attention between the two [\[4\]](#ref_4). The cost is that it must run online for every candidate, so it is deployed only over the output of a cheaper first stage. Dcode uses BGE reranker v2-m3 [\[12\]](#ref_12) over the top sixteen fused candidates. The same cross-encoder is reused, at a different stage and with different passage truncation, to rank the agent's assembled evidence set, which is what allows structural and semantic evidence to be scored by one criterion.

## **2.4 Code Representation and Structure-Aware Retrieval**

Text embeddings trained on natural language transfer imperfectly to source code, and a line of work has addressed this by pre-training on code with structural supervision; GraphCodeBERT [\[6\]](#ref_6), for instance, incorporates data-flow structure into pre-training rather than treating a program as a token sequence. Dcode takes a complementary and deliberately simpler position: Instead of embedding structure into the representation, it keeps structure in a separate, explicit, queryable artifact, specifically a symbol table and a call graph extracted by static analysis, and gives the agent tools to traverse it. The embedding model is used unmodified; we use jina-embeddings-v2-base-code [\[11\]](#ref_11) at 768 dimensions, chosen because it is trained on code and because its long-context capability lets a whole function body be encoded as one unit. The central hypothesis of this project is precisely a claim about this design choice, and Section 5 reports that the claim did not clear its own bar.

## **2.5 Tool-Using Agents**

The ReAct pattern [\[5\]](#ref_5) interleaves reasoning traces with tool invocations, letting a model gather evidence over several steps rather than answering from a single retrieval. Dcode implements this control flow as a LangGraph state machine with five nodes and eleven tools, but makes one deliberate departure from the literature: **the planner is a hand-written rule table, implemented without a language model**. The rule-based planner was chosen to preserve the experimental design. The project's central measurement is an ablation between two arms that differ only in which tools are available; if the planner were itself stochastic, the difference between those arms would also contain the variance of the planner's tool choices, and the causal attribution the ablation exists to provide would be lost. Section 5.9 records the cost of this decision as a genuine product defect rather than an academic trade-off.

## **2.6 Attribution, Grounding, and Hallucination Control**

Measuring whether a generated statement is actually supported by its cited source is an established and difficult problem; Rashkin et al. formalize attribution to identified sources as an evaluable property [\[7\]](#ref_7), and subsequent work has studied how to make language models emit citations at all [\[8\]](#ref_8). Most of this literature must contend with the fact that "does this passage support this claim" has no Boolean answer, and so must be approximated by an entailment model or a judge. Dcode occupies an unusually favorable corner of this problem space: because its corpus is a code index, the specific claim "the location file.py:42 exists and falls inside an indexed chunk" reduces to a single SQL predicate over start and end line numbers, and the answer is Boolean. We exploit this to make verification exact, at the price of verifying only existence and not semantic support, a limitation we state explicitly in Section 5.9.

## **2.7 Evaluation of Generative Systems and Ablation Design**

Evaluating a generative system against a moving target invites the failure mode in which the acceptance criterion is adjusted after the results are seen. The pre-registration literature in the empirical sciences [\[14\]](#ref_14) addresses this by committing to the analysis before the data exist. Dcode adopts the practice directly: the pass criterion is an executable conjunction committed to the repository, the diagnostic ablation arm is excluded from that conjunction in code and pinned by a unit test, and both the current and the superseded scoring conventions are published together in every report artifact. Where an automatic judge would be the standard instrument for scoring answer quality [\[13\]](#ref_13), ours remains a stub, and Section 5.9 reports the consequence: answer quality is not measured in this work at all.

# **3 Approach and Implementation**

## **3.1 End-to-End System Architecture**

The system comprises four application packages and one shared library, deployed as six long-running services plus two on-demand model sidecars. The api package is a FastAPI gateway and the single point of contact for the browser; the agent package is a FastAPI service wrapping a LangGraph state machine; the worker package is a RabbitMQ consumer running the indexing pipeline; the eval package is an offline command-line harness; and shared carries the Pydantic schemas, streaming event definitions, cache-key constructors, and ORM models. A structural property worth stating precisely: **the four application packages import zero Python from one another**. They communicate only over HTTP, AMQP, PostgreSQL, Redis, and one shared volume. What is shared between them is type definitions, not runtime state.

This has one consequence that matters for the credibility of Section 5. The evaluation harness declares exactly two dependencies, an HTTP client and the shared schema package. It is therefore *structurally incapable* of importing the system under test, and can only exercise it the way an external client would. This is a guarantee enforced by the dependency graph through the dependency graph.

## **3.2 Indexing Pipeline**

Submitting a repository is asynchronous. The gateway validates the Git URL against an allowlist that rejects loopback, private, and link-local addresses; checks whether an equivalent URL has already been indexed; writes a row to the repos table; commits that write; and only then publishes a persistent message to a durable RabbitMQ queue before returning HTTP 202. The commit-before-publish ordering is not incidental, the reverse order permits the worker to receive a job referring to a row it cannot read. If publication fails after the row is durable, the row is marked failed and a 503 is returned, so that no repository can be left permanently in a queued state.

The worker consumes with a prefetch count of one and executes a strictly monotonic state machine over four pipeline stages driven by five stage functions: clone, parse, chunk, embed, and graph. The stage sequence is an immutable tuple, each entry carrying its external status, its runner functions, and its in-progress and completion percentages; there is no jump table and no conditional branching. Each stage completion is written to two places: the PostgreSQL repos row, which is the durable truth, and a Redis job-state key, which is the fine-grained snapshot the client polls. Redis failures during this write are swallowed, because a progress snapshot is not worth failing an index over. The job handler is guaranteed not to raise into RabbitMQ, because an exception escaping into the broker causes unbounded redelivery.

## **3.3 AST-Boundary Chunking**

Rather than splitting source files at a fixed character count, Dcode splits them at Python's own syntactic boundaries. For each file, the chunk set is the union of the module docstring, each top-level class, each method directly inside a top-level class, and each top-level function. The recursion is deliberately only two levels deep: nested classes and nested functions do not produce chunks of their own and are absorbed into the enclosing chunk. Each chunk carries its file path, chunk type, parent symbol, symbol name, reconstructed signature, start and end line, and the imports visible to it, and is truncated at twenty thousand characters with an explicit truncation marker.

The benefit of syntactic chunking is that every chunk has a name, a signature, and a line range, so a retrieval hit can be reported as "the HTTPBasicAuth class at auth.py:85" rather than as "passage thirty-seven." This property is what later makes citation verification possible at all: a citation of the form file.py:42 can be checked by asking whether any chunk of that file satisfies start_line ≤ 42 ≤ end_line, and the narrowest containing chunk is selected deterministically. Signature reconstruction uses the AST unparser rather than taking the first physical line, because multi-line function headers with annotations and defaults are common and taking the first line silently truncates them.

## **3.4 Symbol Table and Call-Edge Extraction**

The graph stage assigns every module, class, function, and method a globally unique qualified name derived from its directory path, then walks each function body looking for call expressions and attempts to resolve each callee to a member of that symbol set. Resolution proceeds through a priority chain of six mutually exclusive rules: import aliases, module-local function names, self.attribute resolved along the declared base-class chain, attribute access on a local variable whose type was bound by a literal constructor call, a one-level dotted prefix, and otherwise failure. **Every branch requires the result to land inside the known symbol set; otherwise no edge is created.** The design principle is that missing an edge is safe and inventing one is not.

The base-class walk is a breadth-first search with a depth cap of six and a seen set, so cyclic inheritance hierarchies terminate rather than hanging the index. It is explicitly an *approximation* of method resolution order rather than an implementation of it: C3 linearization is not modeled, so in diamond inheritance a same-named method may resolve to a branch Python itself would not select. Local variable types are bound only by literal constructor assignment, and a variable reassigned later has its type binding discarded rather than guessed.

Four edge types are produced: calls, imports at module granularity, inherits, and references for internal symbols used as values rather than invoked. One implementation asymmetry is deliberate: calls edges are deduplicated on the triple of source, target, and line, because the line number is later used for line-level alignment when the API exposes a function's outgoing calls to the model, whereas references edges are deduplicated on source and target alone and discard the line.

We quantified this stage's precision boundary to establish its precision boundary. On the evaluation corpus the parser visited **2,615 call sites and resolved 316 of them into internal symbols, a resolution rate of 12.1 percent**; the denominator is the set of call sites the worker actually traverses, and the largest unresolved category, 1,076 sites, consists of attribute calls on receivers of unknown type. Resolving those requires type inference, which is a capability the implementation explicitly declines rather than a defect. We regard twelve percent as the correct order of magnitude for purely static AST analysis with no type inference and no import resolver.

## **3.5 Hybrid Retrieval and Weighted Rank Fusion**

Sparse retrieval is an application-layer Okapi BM25 implementation with k1 = 1.2 and b = 0.75, operating over a per-repository corpus loaded into the process and cached in an LRU of eight repositories keyed by repository identifier and index revision. We implemented BM25 in the application rather than using PostgreSQL's full-text search for a reproducibility reason: ts_rank is not BM25, it performs no document-length normalization and its inverse document frequency is not the Okapi form, and a baseline whose exact parameters cannot be declared in the run artifact is not a reproducible baseline. The cost of this decision is explicit and bounded: the first query against a given repository and index revision must load every chunk into the process to build the index, which is a clear scale ceiling rather than a hidden bug. **A tsvector column and a GIN index exist in the schema and are written by nothing; they are acknowledged debt from an earlier design and are slated for removal, and no claim in this report rests on database full-text search.**

Dense retrieval issues a cosine-distance query against a pgvector HNSW index over 768-dimension embeddings. The dimension is fixed into the column definition at the moment the migration executes, so changing it requires rebuilding the database.

Each side returns up to fifty candidates independently. Fusion is weighted Reciprocal Rank Fusion with constant sixty, sparse weight one, and dense weight two. The asymmetric weighting is not arbitrary: at equal weights we observed the dense-only arm's nDCG overtaking the hybrid arm's, and both weighting regimes are pinned by opposing unit tests so that neither can be changed silently. Test files are filtered from the result *after* ranking after, so that the candidate pool and the fusion arithmetic are unaffected by the filter. That filter was added in response to a concrete product defect, asking how a library converts cookies into headers returned the test suite, and it moved the share of retrieved candidates originating under tests/ **from 47 percent to zero**, measured across every arm. We note, as the commit itself does, that no ground-truth file lives under tests/, so this change also mechanically helped the metric; we record the conflict of interest rather than omitting it.

## **3.6 Cross-Encoder Reranking**

The fused pool's top sixteen candidates are re-scored by the cross-encoder, each passage rendered as symbol name, file path, and the first 256 characters of content. Candidates outside the top sixteen do not enter the final result: reranking is not a reordering of all fifty. Final ordering is lexicographic over the cross-encoder score followed by the fused, sparse, and dense scores and then a stable path and line tiebreak, so that ties resolve deterministically. When the reranker is unconfigured the system substitutes an identity rerank; when it is configured but fails, the pipeline retries three times and then falls back to fused order with a warning and continues the query. Read timeouts are deliberately excluded from the retry whitelist, because retrying a slow CPU inference only queues duplicate work onto a single-threaded model server.

## **3.7 The Bounded Agent Loop**

The agent is a LangGraph state machine with five nodes: contextualize, plan, tool_call, synthesize, and groundedness_check, with a conditional cycle between plan and tool_call. The service does not run the graph inside the response coroutine; it returns a streaming response bound to an asyncio queue and schedules the graph as a background task, which is what allows events to be pushed to the client as the graph executes.

Eleven tools are registered, each declaring a Pydantic argument schema, and argument validation occurs before execution before tool execution. Eight tools reach the index over HTTP against the gateway's internal routes; three touch the filesystem directly, and each of those three has a path-traversal test, with interception implemented in two layers, a string-level rejection of absolute paths and parent-directory escapes, followed by a resolved-path containment check.

The step cap is **fourteen**, and the number carries a methodological lesson worth stating: it was raised from eight because we observed the strongest arm terminating at the cap instead of at the planner's decision. **When an agent consistently terminates on its budget rather than on its own judgment, the budget is making the decision and the measurement is not measuring what it appears to.** Failures increment the step counter alongside successes, so the loop length is strictly bounded and a repeatedly failing tool cannot consume extra budget. Beyond the cap there are six additional early-exit conditions, and tool invocations are deduplicated on the pair of tool name and canonicalized arguments, so the planner, being a deterministic function of accumulated observations with no "reconsider" state, cannot produce a cycle.

Failure handling is stratified. **Tool-layer failures degrade**: the error is recorded, the graph transitions to synthesis, and the user receives an answer with a fault notice prepended. **Infrastructure-layer failures terminate**: an error event is emitted and no answer is given. The boundary is a single function. Retry policy differs per layer for reasons specific to each: embedding retries twelve times with exponential backoff because indexing is offline and can wait for a cold model sidecar, while client errors are raised immediately; the reranker retries three times because a query is online and cannot; and the gateway explicitly does not retry the agent, because a streaming response is not idempotent and a retry would duplicate the half-answer already delivered.

## **3.8 Evidence Assembly and Context Budget**

Before synthesis, the agent assembles a single evidence set from two sources with very different shapes. Retrieval observations arrive carrying source text. Call-graph observations arrive carrying only a file path, a line, and a chunk identifier. Handing both to the cross-encoder unchanged would score them on whether they have text to read. The pipeline therefore **hydrates** structural evidence first, fetching source content in one batched request of up to sixty-four chunk identifiers, and then ranks the union with one cross-encoder pass.

Two properties of this stage are deliberate negative design. First, **the ranking features exclude evidence origin and graph distance.** A tunable "prefer graph results" prior fitted on the evaluation set would be a hyper-parameter chosen to make the hypothesis pass; origin is recorded for diagnostics only. Second, the context budget of ten evidence items is **identical for every arm**, which constrains the strongest arm rather than the weakest: the hybrid-only arm has at most five retrieval chunks anyway, so graph evidence must *displace* retrieval evidence to enter the prompt rather than being appended to it. Items beyond the budget have their content cleared but their identifiers retained, so they remain citable and verifiable without consuming context. When evidence is rendered into the prompt, all sources use one identical format, so the model cannot distinguish which tool produced which item and therefore cannot prefer evidence on the basis of provenance rather than content.

## **3.9 Citation Verification and Groundedness**

The citation mechanism has four layers. First, **the server owns the citation namespace**: the model may cite only request-local evidence identifiers of the form \[C1\] that the server issued for this request, and an identifier absent from the catalog fails immediately. Second, **ordinary inline code is not a citation**: a backticked dotted name is formatting, not an evidentiary claim, and the system prompt instructs the model to place identifiers outside backticks. Explicit file.py:42 references remain independently verified regardless of catalog membership. Third, **enforcement precedes redaction, and the score is computed before redaction**. Unverified citations are removed from the answer body and replaced with a placeholder, and only verified citations produce citation events; but the groundedness score is the pre-redaction ratio of verified to total citations. This ordering is the load-bearing detail of the whole mechanism: **scored after redaction, every answer is perfect, because redaction becomes laundering.** Fourth, an answer with **no** citations scores zero rather than one, a deliberate convention rather than a derivation, because scoring it one lets an agent that learns to say nothing achieve a perfect score, and because excluding it from the denominator rewards the same behavior.

Verification is exact and involves no language model. A file:line claim resolves to the narrowest chunk containing that line. A dotted symbol claim narrows candidates in SQL and decides in Python, exact match preferred over suffix match. One detail in the SQL narrowing is worth recording because it is the only place in the system where a silent false positive would be catastrophic: the LIKE pattern is escaped, because the underscore is both extremely common in Python identifiers and a single-character wildcard in SQL, so an unescaped pattern for api.\_get would also match api.aget.

Two distinct footnotes are appended below the acceptance threshold of 0.95, depending on whether the answer had citations that failed or had no citations at all. They are separate because an answer with zero citations also scores zero, and telling such a user that "zero unverified citations were removed" would be literally true and globally misleading.

## **3.10 Streaming Protocol and the Four-State Turn**

The agent streams seven event types over Server-Sent Events, a closed set with Pydantic payloads: thought, tool_call, tool_result, partial_answer, citation, final_answer, and error. Because the query is a POST with a JSON body, the browser's EventSource is unusable and the client implements a hand-written parser over the fetch reader, splitting on the blank-line delimiter that the server's encoder emits.

Three invariants are guaranteed by construction by construction. **All citation events follow every partial answer and precede the final answer**, because they are not emitted inside the graph at all; they are emitted after the graph returns. This is forced by the semantics: a citation is an assertion that a location exists, an assertion may only be made after verification, and verification requires the complete answer text from which to extract citations. **Stamping citations mid-stream is therefore temporally impossible, not merely undesirable.** Second, a tool call and its result share a step number. Third, every emitted citation is verified, because the state's citation list is replaced wholesale by the enforced set.

These invariants force a fourth turn state in the client. A stream that closes without a final answer is neither done nor error; it is interrupted, and the distinction is epistemic rather than a matter of severity: done means verification ran and passed, error means a step failed, and interrupted means **verification never ran**. The consequence is concrete. Because citations flush an instant before the final answer, an interrupted turn may already hold several individually verified citations while its body was never redacted. Binding them would stamp prose that has not earned the guarantee. So an interrupted turn renders its draft in a demoted style titled "Draft · never verified," binds no citations, shows no sources footer, and uses a neutral status color instead of amber, because amber, in this design, means "checked and failed."

## **3.11 Caching, Idempotency, and Reproducibility**

Four cache key spaces are constructed in one shared module which callers are forbidden to bypass. Embedding cache keys are content-addressed by model and text hash and never expire. Query cache keys fold the bounded conversation history into the digest so that a context-dependent follow-up cannot collide with the same question asked single-turn, using a unit-separator byte as the boundary because it cannot appear in the JSON; with empty history the digest is byte-identical to the earlier single-turn key, so adding multi-turn support orphaned no cached answers. Only streams containing no error event are written back to the cache.

The tool cache key illustrates a reproducibility hazard we encountered directly. It is derived from the tool name, repository identifier, index revision, and a hash of the arguments. The retrieval mode is therefore a **tool argument as a tool argument**, because if the mode were arm-level state outside the arguments, the dense-only arm's search and the hybrid arm's search would collide on one cache entry and two baselines would silently contaminate each other. The index revision was added later for the analogous reason at corpus granularity: without it, re-indexing a repository left every cached tool result addressable by the same key, so the agent answered from the previous generation of the corpus. It is a keyword-only parameter with no default, specifically so that a new call site cannot reintroduce the bug. Repository submission is idempotent on URL across six reusable states, with failed deliberately excluded, since a previous failure is exactly when a user wants to retry.

## **3.12 Configuration, Deployment, and Generated Figures**

All tunable parameters flow through environment-driven settings objects in the shared package. Embedding and reranker access is behind a provider abstraction offering either a self-hosted sidecar or a hosted API, defaulting to the sidecar so that environments predating the switch retain their behavior exactly. The stack runs locally under Docker Compose with the two model sidecars behind profiles, and is deployed behind HTTPS with a session gate, a per-session daily query budget, and a readiness probe that checks not only database and cache connectivity but also that the configured embedding dimension matches the one the database was built with.

One reproducibility mechanism deserves separate mention because it is unusual and because it governs this report. **Every evaluation figure displayed in the product and in the project's own documentation is generated from the recorded results directory by a script, never transcribed by hand, and the lint stage fails if any displayed figure has drifted from its source.** Figures in Section 5 of this report are quoted from those generated blocks and from a numeric ledger in which each entry carries its evidence grade and the qualification that must accompany it.

# **4 Data and Data Analysis**

## **4.1 Data Sources**

The evaluation corpus is a single repository: the psf/requests Python HTTP library, indexed at one pinned commit. The index consists of **726 chunks and 724 symbols across 37 Python files**, with **473 edges, a figure that is the sum of four edge types, of which the call edges are 303**, comprising 72 references, 65 imports, and 33 inheritance edges. The embeddings are 768-dimensional and the index contains no zero vectors. The chunk type distribution is 489 methods, 146 functions, 72 classes, and 19 module docstrings. Zero files were skipped for exceeding the size limit, failing to decode, or failing to parse, so the skip paths were not exercised by this corpus.

Two properties of this dataset must be stated up front rather than in a limitations paragraph. **This is one repository.** Nothing measured here generalizes, and the project's own provenance artifact says so in those words. And **the recorded run was executed against an older generation of the call graph**: improvements to call resolution have since been committed but require a re-index to take effect, and we measured the difference offline at 303 versus 316 call edges, a 4.3 percent increase, with the other three edge types identical item for item.

## **4.2 Why This Data Is Interesting**

requests was chosen for three reasons. It is heavily object-oriented, so it stresses exactly the resolution cases a purely static analyzer handles poorly and thereby gives an honest rather than a flattering picture of the call graph's coverage. It has real architectural depth, session handling, redirect resolution, adapter dispatch, authentication, so architecture-level questions about it have genuine multi-file answers rather than being lookup questions in disguise. And it is small enough that the entire ground-truth set could be human-verified against the index, which is what allowed us to confirm that the retrieval ceiling is not an artifact of missing content.

That confirmation was performed explicitly. The **62 deduplicated gold chunks** referenced by the question set were checked item by item: all 62 are present in the index, none has a null or zero embedding, and none lies under a test path where the post-ranking filter would remove it. **The mathematical ceiling on recall is therefore 1.0, and any shortfall is a property of the system and does not reflect missing corpus content.** The gold chunks are 28 methods, 21 functions, and 13 classes, with line counts ranging from 2 to 453 and a mean of 44, both extremes being unfavorable to retrieval.

## **4.3 Structured Portions That Helped with Chunking**

Two structural properties of Python source shaped the chunking decision. First, the language's own grammar already provides the boundary a retrieval unit wants: a function or method is a semantically self-contained span with a name, a signature, and a line range, so the chunker needs to invent no boundary heuristic and no overlap window. Second, the qualified-name hierarchy implicit in the module and class structure gives every chunk a stable identifier that can be recomputed rather than stored, which is what lets the symbol table and the chunk table be joined and, downstream, what lets a citation of a symbol name be verified against the same index that produced the chunk.

The chunker's two-level recursion limit is the one place where this alignment is imperfect: nested functions and nested classes do not produce their own chunks and are absorbed into their enclosing chunk, so they cannot be retrieved or cited independently. We accepted this because the alternative, unbounded recursion, fragments closures and decorators away from the context that makes them interpretable.

## **4.4 Preprocessing Pipeline**

Preprocessing is the indexing pipeline described in Section 3.2, executed by the worker by the worker, and it is idempotent in the sense that re-indexing a repository replaces its chunks and increments its index revision within one transaction. The stages are: shallow clone with a timeout; parse, which walks the tree for Python files, skips ten directory patterns, and records a warning rather than failing for any file over one megabyte, any file that fails to decode, and any file with a syntax error; chunk, which is pure in-memory AST segmentation; embed, which batches chunks to the embedding sidecar with a content-addressed cache in front of it and validates the returned dimension before persistence; and graph, which deletes and rebuilds the symbol and edge tables, flushing to obtain symbol identifiers before inserting edges that reference them.

One defect found during our own audit belongs in this section because it is a preprocessing artifact rather than a retrieval one. The symbol table deduplicates on qualified name and **retains the first record**, while \@overload type stubs are declared before their real implementations. The result is that **9 symbols, accounting for 20 discarded records and 2.8 percent of chunks, resolve to three-line type stubs rather than to implementations**; a definition lookup on such a symbol opens the stub. The fix is to skip decorated overload stubs when building symbols; it is recorded and not yet applied.

## **4.5 Exploratory Analysis**

Three observations from the indexed corpus justify downstream design decisions. First, the call-resolution funnel is steep and its shape is informative: of 2,615 visited call sites, 316 resolve, and the unresolved remainder is dominated by 1,076 attribute calls on receivers of unknown type, followed by 897 bare-name calls to builtins, standard library, and third-party functions. This distribution says the missing capability is type inference specifically, not analysis quality generally. Second, gold chunk sizes are strongly bimodal, with eight chunks of five lines or fewer, seven of them exception classes, and one of 453 lines. Very short chunks carry little lexical or semantic signal, and very long ones dilute it; both tails are adversarial for retrieval, and both are present. Third, the two question-source families differ systematically in shape: reverse-constructed questions average 4.29 gold targets across 2.94 files versus 2.12 across 1.38 for manually written ones. This difference is the basis of the confound analyzed in Section 5.9.

## **4.6 Question Set and Evaluation Artifacts**

The question set is a frozen JSONL file of **33 questions with a recorded SHA-256 checksum, committed before any baseline ran**, stratified into 5 single-hop (L1), 16 cross-file (L2), and 12 architecture-level (L3) questions. Sixteen were written manually and seventeen were reverse-constructed from the indexed call relationships of the corpus. **The stratification labels are human annotations; there is no classifier in the code that assigns them**, and the only automated check is a count. Each question declares ground-truth targets that the harness resolves to chunk identifiers at load time, and the resolver **raises** if an anchor resolves to zero or to multiple chunks, so a question whose answer is not in the index cannot silently pass through and produce a plausible-looking low recall, the run aborts instead.

The recorded artifacts of a run are the run configuration, per-question records, per-arm metrics, a taxonomy breakdown, a suite summary, and the H1 report, all written by the harness, plus a hand-authored provenance file recording the corpus commit, the model identifiers, the observation basis, and twelve declared limitations. We flag one property of the provenance file explicitly because a reader is owed it: **it is not harness output**, and the harness writes no timestamp at all.

# **5 Results and Evaluation**

## **5.1 Evaluation Metrics and Rationale**

Retrieval is scored by Recall@5, Reciprocal Rank, and nDCG@5, with binary relevance throughout, the three metric functions perform set membership against the gold chunk identifier set and nothing else. Recall@5 is reported because the product surfaces a bounded evidence set and an answer citing evidence outside it is invisible to the user. Reciprocal Rank captures whether the first correct piece of evidence appears early. nDCG@5 is included because it is the only one of the three sensitive to the ordering of multiple correct items [\[9\]](#ref_9), with the ideal gain truncated at k in the standard way. The composite score used by the decision rule is the unweighted mean of the three.

The scoring protocol requires careful statement because it changed during the project and because it determines what the numbers mean. Under the current protocol, named uniform_final_verified_evidence_v2, **every agent arm is scored on the ordered set of verified citations in its answer, truncated to five**, not on its retrieval candidates. The consequence is that **these figures measure what the answer ultimately cited, not what retrieval located.** The distinction is not cosmetic: the candidate-level retrieval recall of the hybrid arm, the ablation arm, and the full system are **identical at 0.560**, because all three share one retrieval path, and every difference between them in the tables below arises after retrieval. We regard this as the correct choice for a system whose product claim is about grounded answers, evidence found but not cited is, to a user, evidence not found, but it must not be reported as a retrieval benchmark.

Answer quality is not evaluated in this work. The judge is a stub, and the pairwise win-rate field is null throughout the recorded artifacts. **We measured whether the system finds the right code and whether its citations exist; we did not measure whether its explanations are good.**

## **5.2 The Baseline Ladder and the Pre-Registered Decision Rule**

Five arms were run. B1 is BM25-only sparse retrieval answering from a template; it emits no citations, its groundedness is a hard-coded constant and is not measured, and it is a retrieval reference outside the decision. B2 is dense-only retrieval, B3 is hybrid retrieval with reranking and no tool expansion, B3.5 is the full agent with graph and reference tools disabled, and B4 is the full system. A sixth arm, B0, queries an external code search service; it is a floor reference, is excluded from the decision, and is **the only figure in the project that cannot be regenerated from committed bytes** because it queries a live external index.

The property that makes the ladder interpretable is that **the four agent arms share one synthesis model, one prompt, one citation protocol, and one guardrail.** Their only difference comes from a single mapping table from arm mode to a pair of retrieval mode and expansion policy. If the arms differed in any other respect, the differences between them would not be a causal decomposition.

The pass criterion was pre-registered as a conjunction: the full system must exceed **both** rivals by at least **0.050** composite points on **both** the cross-file and architecture levels. Four comparisons, all four required. Figures below are the mean of three repeats.

## **5.3 Retrieval Results**

Aggregate metrics across all 33 questions:

  ------------------------------------------------------------------------------------------------------
  **Baseline**                              **Recall@5**     **MRR**     **nDCG@5**    **Groundedness**
  ---------------------------------------- -------------- ------------- ------------- ------------------
  B1 BM25 sparse                               0.390          0.563         0.376           1.000

  B2 Dense RAG                                 0.489          0.702         0.524           1.000

  B3 Hybrid + rerank                           0.553          0.795         0.587           1.000

  B4 Dcode (hybrid + call graph + agent)       0.638          0.882         0.664           1.000
  ------------------------------------------------------------------------------------------------------

Recall@5 broken down by question level, which is the ladder that did hold:

  -------------------------------------------------------------
  **Level**          **n**   **B1**   **B2**   **B3**   **B4**
  ----------------- ------- -------- -------- -------- --------
  L1 single-hop        5     0.600    1.000    1.000    1.000

  L2 cross-file       16     0.407    0.494    0.546    0.619

  L3 architecture     12     0.279    0.271    0.376    0.512
  -------------------------------------------------------------

Both tables are generated from the recorded results directory directly from the recorded results. The monotone ordering across arms holds on every metric and at every level except one, dense-only retrieval scores marginally below sparse-only on architecture questions, which is consistent with architecture questions requiring multiple distant pieces of evidence that neither single-shot retriever assembles.

## **5.4 The H1 Verdict**

**The decision is unsupported.** Three of the four required comparisons clear and one misses:

  -------------------------------------------------------------------------------------------
  **Level**          **n**    **B2**   **B3**   **B4**   **vs B2**   **vs B3**   **Cleared**
  ----------------- -------- -------- -------- -------- ----------- ----------- -------------
  L2 cross-file        16     0.579    0.671    0.715     +0.136      +0.044         no

  L3 architecture      12     0.384    0.462    0.632     +0.247      +0.169         yes
  -------------------------------------------------------------------------------------------

We do not withdraw or soften this. On architecture-level questions, the hardest tier and the main target of the hypothesis, the system exceeds the bar by 3.4× against hybrid retrieval and 4.9× against flat vector RAG, and does so independently in all three repeats. On cross-file questions it clears against flat vector RAG by 2.7× the bar and **misses against hybrid retrieval by 0.006**. Because the rule is a conjunction, one miss decides it.

Two disclosures belong beside this verdict rather than in a footnote. First, **the scoring protocol changed, and the change made our own conclusion worse.** The superseded protocol scored the full system on its verified evidence while scoring its rivals on retrieval top-k, an asymmetry. Making the rule uniform across all four agent arms moved the cross-file margin downward across the bar; on this data the old protocol would have returned supported and the new one returns unsupported. We report the direction of that change, not the superseded margins, which belong to a protocol we ourselves discarded. Second, **groundedness was removed from the composite after four runs had missed the four-term bar, and since it is 1.000 everywhere this is arithmetically equivalent to multiplying every margin by 4/3, that is, to lowering the threshold from 0.050 to 0.0375.** We call this a lowered bar because it is one. Three things can be checked in defense: it was declared and committed before the run it judges, the four-term reading is published alongside in every report artifact, and **the four-term reading also returns unsupported.** The lowered bar bought nothing.

## **5.5 The B3.5 Ablation: Separating the Call Graph from the Agent Loop**

The difference between the full system and hybrid retrieval moves whenever either the call graph or the multi-step evidence gathering changes, so it cannot attribute the improvement to either. We therefore added a fifth arm that holds the agent fixed and removes only the graph tools, which decomposes the difference:

*(full system − hybrid) = (full system − no-graph agent) + (no-graph agent − hybrid)*

  ---------------------------------------------------------------
  **Level**          **call graph**   **agent loop**   **ratio**
  ----------------- ---------------- ---------------- -----------
  L2 cross-file         +0.0218          +0.0221         1.01×

  L3 architecture       +0.0226          +0.1466         6.48×
  ---------------------------------------------------------------

**These are diagnostic quantities and are excluded from the decision rule in code, pinned by a unit test**, because promoting an arm into the pass criterion after seeing results is exactly the retroactive rule change that pre-registration exists to prevent. Read with that caveat, the result is the most informative finding in the project: **on architecture questions the agent's multi-step evidence gathering is worth roughly six times the call graph, while on cross-file questions the two are comparable.** The six-fold ratio holds only at the architecture level and must not be stated without it. Without this arm, the +0.147 would have been reported as the call graph's contribution.

The ablation also exposed a measurement defect we consider more instructive than the ablation itself. The tool set used to count "how much ground truth did the graph find" previously included a file-outline tool that **the no-graph arm retains**. The no-graph arm was consequently credited with graph hits. **A measurement that cannot distinguish an arm with the graph from an arm without it is not biased high; it is measuring the wrong object.** The remedy was to collapse the tool set into one shared frozen set consumed by both the agent's arm-level tool exclusion and the harness's origin counting, since the two lists had drifted apart in both directions.

## **5.6 Variance Across Repeats**

Answer synthesis is stochastic; retrieval is deterministic. Three repeats were therefore run, and the most important number in this evaluation is not any margin but the spread between them. The cross-file margin against hybrid retrieval across three identical repeats, with identical code, questions, and index, was **+0.0376, +0.0057, and +0.0884**, and **one of the three repeats returned supported on its own.** The range is 0.083, **wider than the 0.050 bar being compared against.** The third repeat cleared not because the full system improved but because its rival dropped.

The shortfall of 0.0061 should be read against a between-repeat standard deviation of 0.034 under the population convention; the sample-standard-deviation estimate is 0.042: **the shortfall is roughly one-fifth of the noise.** Our conclusion about the cross-file level is therefore not "we narrowly missed" but "**an effect of this size is not resolvable at this question count**," and we decline to report the favorable repeat as a result. Resolving a difference this small by repetition alone would require on the order of a hundred runs; the correct remedy is more cross-file questions, or a second corpus, and explicitly not further system tuning, since any tuning gain of this magnitude could not be attributed to the tuning.

A sanity check supports the attribution of this variance to synthesis rather than retrieval: the BM25 arm's metrics are **bit-for-bit identical across all three repeats**, and the dense arm's recall is identical across repeats while its ranking metrics move, indicating that what varies between runs is the order in which evidence is cited, not the set.

## **5.7 Groundedness as a Runtime Signal**

Groundedness is 1.000 for every arm, and the figure is only interpretable alongside a second one: **the count of answers with no citations is zero across all arms.** The two are paired by necessity, because under this system's convention an answer with no citations and an answer whose every citation failed both score zero, and the mean alone cannot separate them. With the zero-count confirmed, the 1.000 means citations were made and all of them verified. Two further qualifications: the BM25 arm's 1.000 is a **literal constant in the template answer path, not a measurement**, whereas the agent arms' values are measured; and groundedness is no longer a term in the composite, for the reasons disclosed in Section 5.4.

The mechanism this figure reports has demonstrably done real work during the project's history rather than being uniformly satisfied. In a controlled nine-run experiment on a single arm, unifying the symbol-resolution rule between the retrieval tools and the verification guardrail, which had previously disagreed and caused the guardrail to delete symbols reported by a tool as found, moved verified citations **from 48-54 to 62-67 and redaction markers from 17-21 down to 9-13**, with symbol-form citations surviving verification for the first time. We note that those runs are single-arm and carry no H1 verdict, and that the experiment's own report cautions that its counts are evidence while its means are weak at that sample size; we quote only the counts.

## **5.8 Discussion**

Four observations stand out. First, **the project's headline feature is not what produced its results.** The call graph's isolated contribution is real, consistent, and small; the multi-step evidence gathering is what carries the architecture-level result. This was discovered by an ablation we were not required to build, and it downgraded our own central claim.

Second, **the level at which the system wins is the level where multi-hop evidence assembly matters most**, which is a coherent story for a clear reason: single-hop questions are saturated by every arm at 1.000 recall, cross-file questions are partially served by a single strong retrieval, and only architecture questions require assembling evidence that no single query returns.

Third, **the scoring protocol determines what "recall" means, and ours measures citation behavior and does not directly measure retrieval reach.** Nine of thirty-three questions in one repeat have a recall ceiling below 1.0 for the full system, not because the evidence was not retrieved but because the answer cited fewer verified items than the question has gold targets. One question found all three correct pieces of evidence, verified all three, and wrote all three into its answer, but it produced six verified evidence items. The third gold item ranked sixth and was removed by the top-five cutoff, so its recall is 0.667 rather than 1.0. We reproduced all three metrics for that question by hand and they match the recorded values digit for digit, which is our check that the implementations do not deviate from the standard definitions.

Fourth, and most usefully for future work, **the largest residual gap is not a capability gap but a blind spot**: we know what the agent cannot do, but we do not know how good its answers are, because the judge was never connected.

## **5.9 Confidence and Threats to Validity**

We record six threats, ordered by how much they would change a reader's interpretation.

**One repository, thirty-three questions.** Nothing here generalizes, and we make no claim that it does. The recorded provenance file states this in those words.

**The reverse-constructed questions carry a structural bias we recorded and did not correct.** Seventeen of the thirty-three questions were derived from the call graph the system itself produces, and **a question set derived from a graph cannot contain the flows that graph misses.** The known blind spots, including the lack of type inference and unresolved attribute calls, are by construction absent from the questions. We tested whether the bias materialized in the metrics and found that it did not: the call graph's isolated contribution is *smaller* on reverse-constructed questions (+0.018) than on manually written ones (+0.028), and the fraction of questions citing at least one graph-sourced item is nearly identical between the two families. **This does not establish that the bias is absent.** It establishes only that it did not show up in the metrics, and a bias whose form is "what the question set omits" cannot be measured with the question set's own metrics.

**The stratification and the question source are confounded.** All five single-hop questions are manually written, all seventeen reverse-constructed questions are cross-file or architecture-level, and their gold sets are roughly twice as large. **"The system leads on architecture questions" and "the system leads on reverse-constructed questions" cannot be separated in this data.** We discovered this confound while auditing for this report and added it to the recorded limitations after the run, annotated as such.

**Answer quality is unmeasured.** The judge is a stub. This is a blind spot and remains unmeasured, and we rank it as the highest-priority gap.

**The planner is a rule table, and its generalization is poor.** Routing depends on keyword tables, so an architecture question phrased without any of those keywords terminates after one retrieval. Worse, **an external observer cannot distinguish "the planner decided there was no next step" from "the planner did not understand the question"**; both cases appear in the stream as a single search followed by an answer. This is a real product defect and we decline to present it as a design choice; it was accepted for the experimental reason given in Section 2.5, and Section 6 states what we would change.

**Verification checks existence, not support.** A citation to a location that genuinely exists but does not substantiate the claim attached to it passes this guardrail. Closing that gap requires the judge, and is the point at which the exact Boolean predicate that makes this system's verification cheap would be replaced by a probabilistic one, which would also require reporting the predicate's own accuracy.

# **6 Conclusions**

Dcode demonstrates that a code understanding system can be built such that every factual reference it presents has been checked against its own index before display, and that such a system can be evaluated under a pre-registered rule strict enough to return a negative verdict on its own central claim. The system indexes a Python repository into syntax-bounded chunks, a symbol table, and a static call graph; retrieves through weighted rank fusion of lexical and dense signals followed by cross-encoder reranking; gathers evidence through a bounded eleven-tool agent whose failures degrade while allowing recoverable failures to degrade gracefully; and synthesizes an answer in which the model may cite only server-issued identifiers, with unverified citations redacted and the score taken before redaction.

The pre-registered hypothesis is recorded **unsupported**: three of four required comparisons clear, and the fourth misses by 0.006 against a between-repeat standard deviation of 0.034. We report that miss as unresolvable as statistically unresolved. The result that survives is at the architecture level, where the system exceeds the bar by 3.4× and 4.9× in every repeat independently.

The most valuable outcome of the project is methodological, and it cost us our headline claim. The ablation arm we added to decompose the improvement showed that on architecture questions the agent's multi-step evidence gathering contributes roughly six times what the call graph contributes, and that on cross-file questions the two are comparable. **That arm is excluded from the decision rule in code, so the finding that most favors an alternative reading of our own project cannot rescue its verdict.** We consider this the correct trade: promoting a new arm into a pass criterion after seeing its results would change the rule after the fact, and a verdict that moves depending on which arm is measured how is not a verdict. The corollary is a lesson we would carry to any future evaluation: the failure mode that is hardest to catch is not a low score but a measurement that quietly measures the wrong object, because it does not raise an error. We found one such defect when the statistic intended to measure the call graph credited an arm that had no call graph.

Four directions follow, ordered by cost. **Re-index and re-run**, since the improved call resolution is committed but inactive and the recorded verdict depends on the older graph; this is the cheapest step and the current result directly depends on it. **Add cross-file questions and a second corpus**, since sixteen questions are too few for the effect size and one repository supports no generalization; more repeats are the wrong remedy. **Connect the judge**, which is the highest-priority gap because it is the only blind spot rather than a known limit, and because it invalidates nothing already reported; groundedness and the retrieval metrics do not depend on it. **Replace the rule-based planner with model-driven tool selection** if the goal shifts from measurement to shipping, retaining the step cap, the arm-level tool exclusion, and the argument-level deduplication as guardrails as guardrails, and restoring measurability by giving the planner its own temperature setting, quantifying planner variance in an A/A experiment, and recording tool-call sequences, which are not currently logged.

# **References**

[]{#ref_1 .anchor}\[1\] S. E. Robertson and H. Zaragoza, "The Probabilistic Relevance Framework: BM25 and Beyond," Foundations and Trends in Information Retrieval, vol. 3, no. 4, pp. 333-389, 2009. <https://doi.org/10.1561/1500000019>

[]{#ref_2 .anchor}\[2\] G. V. Cormack, C. L. A. Clarke, and S. Buettcher, "Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods," in Proc. SIGIR, Boston, 2009, pp. 758-759. <https://doi.org/10.1145/1571941.1572114>

[]{#ref_3 .anchor}\[3\] P. Lewis et al., "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks," in Proc. NeurIPS, 2020. <https://arxiv.org/abs/2005.11401>

[]{#ref_4 .anchor}\[4\] R. Nogueira and K. Cho, "Passage Re-ranking with BERT," arXiv preprint arXiv:1901.04085, 2019. <https://arxiv.org/abs/1901.04085>

[]{#ref_5 .anchor}\[5\] S. Yao, J. Zhao, D. Yu, N. Du, I. Shafran, K. Narasimhan, and Y. Cao, "ReAct: Synergizing Reasoning and Acting in Language Models," in Proc. ICLR, Kigali, 2023. <https://arxiv.org/abs/2210.03629>

[]{#ref_6 .anchor}\[6\] D. Guo et al., "GraphCodeBERT: Pre-training Code Representations with Data Flow," in Proc. ICLR, 2021. <https://arxiv.org/abs/2009.08366>

[]{#ref_7 .anchor}\[7\] H. Rashkin et al., "Measuring Attribution in Natural Language Generation Models," Computational Linguistics, vol. 49, no. 4, pp. 777-840, 2023. <https://arxiv.org/abs/2112.12870>

[]{#ref_8 .anchor}\[8\] T. Gao, H. Yen, J. Yu, and D. Chen, "Enabling Large Language Models to Generate Text with Citations," in Proc. EMNLP, Singapore, 2023. <https://arxiv.org/abs/2305.14627>

[]{#ref_9 .anchor}\[9\] K. Jarvelin and J. Kekalainen, "Cumulated Gain-Based Evaluation of IR Techniques," ACM Transactions on Information Systems, vol. 20, no. 4, pp. 422-446, 2002. <https://doi.org/10.1145/582415.582418>

[]{#ref_10 .anchor}\[10\] Y. A. Malkov and D. A. Yashunin, "Efficient and Robust Approximate Nearest Neighbor Search Using Hierarchical Navigable Small World Graphs," IEEE Transactions on Pattern Analysis and Machine Intelligence, vol. 42, no. 4, pp. 824-836, 2020. <https://arxiv.org/abs/1603.09320>

[]{#ref_11 .anchor}\[11\] M. Gunther et al., "Jina Embeddings 2: 8192-Token General-Purpose Text Embeddings for Long Documents," arXiv preprint arXiv:2310.19923, 2023. <https://arxiv.org/abs/2310.19923>

[]{#ref_12 .anchor}\[12\] J. Chen, S. Xiao, P. Zhang, K. Luo, D. Lian, and Z. Liu, "BGE M3-Embedding: Multi-Lingual, Multi-Functionality, Multi-Granularity Text Embeddings Through Self-Knowledge Distillation," arXiv preprint arXiv:2402.03216, 2024. <https://arxiv.org/abs/2402.03216>

[]{#ref_13 .anchor}\[13\] L. Zheng et al., "Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena," in Proc. NeurIPS Datasets and Benchmarks, 2023. <https://arxiv.org/abs/2306.05685>

[]{#ref_14 .anchor}\[14\] B. A. Nosek, C. R. Ebersole, A. C. DeHaven, and D. T. Mellor, "The Preregistration Revolution," Proceedings of the National Academy of Sciences, vol. 115, no. 11, pp. 2600-2606, 2018. <https://doi.org/10.1073/pnas.1708274114>

[]{#ref_15 .anchor}\[15\] N. Reimers and I. Gurevych, "Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks," in Proc. EMNLP, Hong Kong, 2019, pp. 3982-3992. <https://arxiv.org/abs/1908.10084>
