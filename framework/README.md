# Harness Closed-Loop Framework

This directory is the framework product. It can be developed, tested, versioned,
and released independently of the skill pack at the repository root.

## Layout

```text
framework/
├── kernel/
│   ├── pyproject.toml          # harness-closed-loop
│   └── closed_loop/            # contracts, validation, rules, gates, run records
├── runtime/
│   ├── pyproject.toml          # harness-closed-loop-runtime
│   └── closed_loop_runtime/    # scheduler, locks, engines, runner, checks
├── contracts/
│   ├── pyproject.toml          # harness-document-contracts
│   └── document_contracts/     # artifact profiles and document contracts
├── pipeline/                   # default project control-plane template
├── examples/                   # runnable, customizable end-to-end examples
├── install.py                  # framework installer (kernel + runtime + pipeline)
└── tests/                      # framework tests
```

Dependency direction is one-way:

```text
closed_loop_runtime  ->  closed_loop  ->  document_contracts
                             (kernel never imports the runtime)
skill adapters are referenced by pipeline/bindings.yaml; they are not kernel dependencies
```

## Install the framework

From a source checkout, install the framework into a project and into the
Python interpreter used by `python3`:

```bash
python framework/install.py --target /path/to/project
```

The command installs the three wheels (`harness-closed-loop`,
`harness-closed-loop-runtime`, `harness-document-contracts`) and copies the
control-plane template to `<project>/pipeline/`. Skill adapters are installed
separately by the root installer.

Each package also has its own `pyproject.toml`, so it can be built or installed
on its own:

```bash
python -m pip install ./framework/contracts
python -m pip install ./framework/kernel
python -m pip install ./framework/runtime
```

## Commands

Kernel and runtime have separate CLIs:

```bash
python3 -m closed_loop validate-flow ...
python3 -m closed_loop evaluate-rules ...
python3 -m closed_loop control gate ...

python3 -m closed_loop_runtime run ...
python3 -m closed_loop_runtime dispatch ...
python3 -m closed_loop_runtime schedule tasks ...
python3 -m closed_loop_runtime lock status ...
```

The DSH adapter and its host-bridge protocol live in
[pipeline/adapters](pipeline/adapters/README.md).

## Examples

`examples/` contains concrete end-to-end cases you can run and copy to build your
own business scenario. Start with the [examples index](examples/README.md):

```bash
python3 framework/examples/book-reservation/run_example.py --output /tmp/book-reservation-demo
```

The book-reservation case demonstrates capability contracts, a custom Flow,
bindings (local command adapters and a skill binding reference), Rule Packs,
a project gate policy, and generated requirement/design/code/test/release
artifacts. It uses only command adapters, so it runs without an LLM, a skill
pack, or a DSH host; see [its README](examples/book-reservation/README.md) for
the walkthrough and customization guide.

## Tests

Run the framework suite from the framework root or from the repository root:

```bash
cd framework && python3 -m pytest tests -q
python3 -m pytest framework/tests -q
```

The repository-root `install.py` and `package.py` compose this framework with
the skill adapters for the combined distribution.
