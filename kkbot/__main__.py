import argparse
import asyncio
import os
import sys
from pathlib import Path
from .plugins.agent.service import DEFAULT_MAX_ITERATIONS, Config, run_agent
from .plugins.model.providers import OpenAICompatibleModel
from .plugins.observability.logging import configure as configure_logging
from .plugins.settings.paths import AppPaths, initialize


def main():
    parser = argparse.ArgumentParser(description='Run kkbot')
    parser.add_argument('prompt', help='User request')
    parser.add_argument('--data-dir', type=Path, default=AppPaths.default().data)
    parser.add_argument('--workdir', type=Path, default=AppPaths.default().workspace)
    parser.add_argument('--max-iterations', type=int, default=DEFAULT_MAX_ITERATIONS)
    args = parser.parse_args()
    key = os.getenv('OPENAI_API_KEY')
    if not key:
        parser.error('Set OPENAI_API_KEY')
    initialize()
    # This entry point runs the agent without mounting plugins, so the logging
    # plugin never gets a chance to install the sinks.
    configure_logging()
    model = OpenAICompatibleModel(key, os.getenv('OPENAI_MODEL', 'gpt-4o-mini'), os.getenv('OPENAI_BASE_URL', 'https://api.openai.com/v1'))
    try:
        state = asyncio.run(run_agent(args.prompt, model, Config(data_dir=args.data_dir, workdir=args.workdir, max_iterations=args.max_iterations)))
    except Exception as exc:
        print(f'Run failed: {exc}', file=sys.stderr)
        return 1
    if state['status'] == 'completed':
        print(state['final_answer'])
        return 0
    print(f"{state['status']}: {state.get('stop_reason', 'unknown')}", file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
