"""
Travel Africa: the application.

    python main.py                 run the whole application
    python main.py --refresh       force a data refresh first (downloads everything again)
    python main.py --skip-pipeline start without touching the data
    python main.py --serve         (development only) show the web UI instead of the terminal question loop

What "the whole application" means:
  1. pipeline.py startup  - download (only what is stale), parse, chunk, index (only if the chunks changed).
                            Runs as a separate process so its memory is freed before the server loads the model.
  2. production (APP_ENV missing or "production"): start the web server (server.py). Never asks for keyboard input.
     development (APP_ENV=development in .env):    ask questions in the terminal.

The environment comes from the .env file; see .env.example.
"""
import argparse
import logging
import os
import subprocess
import sys
import time

from app.config import APP_HOST, APP_PORT, BASE_DIR, ENVIRONMENT, IS_DEV
from app.logging_setup import setup_logging

log = logging.getLogger("main")


def run_pipeline(mode):
    #separate process: the embedding model used for indexing is released before the server loads its own copy
    command = [sys.executable, str(BASE_DIR / "pipeline.py"), mode]
    log.info("running: %s", " ".join(command))
    return subprocess.run(command, cwd=BASE_DIR).returncode


def serve():
    import uvicorn

    log.info("starting the web server on http://%s:%s", APP_HOST, APP_PORT)
    #one worker: every worker would load its own copy of the embedding model
    uvicorn.run("server:app", host=APP_HOST, port=APP_PORT, reload=False, workers=1, log_config=None)


def development_loop():
    """Ask questions in the terminal. Development only."""
    if not sys.stdin.isatty():
        log.warning("no interactive terminal: skipping the question loop")
        return

    #heavy imports only when the loop is really used
    from openai import OpenAI
    from sentence_transformers import SentenceTransformer
    from src.rag.rag import answer_question, NVIDIA_BASE_URL
    from src.rag.vector_store import create_collection, COLLECTION_NAME, EMBEDDING_MODEL, VECTOR_DB_DIR

    api_key = os.getenv("NVIDIA_API_KEY")
    if not api_key:
        log.error("NVIDIA_API_KEY not found in .env")
        return

    embedding_model = SentenceTransformer(EMBEDDING_MODEL)
    collection = create_collection(VECTOR_DB_DIR, COLLECTION_NAME)
    if collection.count() == 0:
        log.error("the vector database is empty")
        return
    nvidia_client = OpenAI(base_url=NVIDIA_BASE_URL, api_key=api_key)

    print("\nTravelAfrica RAG Assistant (development mode)")
    print("Type 'exit' to quit.")

    while True:
        try:
            question = input("\nQuestion: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if question.lower() in {"exit", "quit"}:
            break
        if not question:
            continue

        started = time.time()
        try:
            result = answer_question(question=question, collection=collection, embedding_model=embedding_model,
                                     nvidia_client=nvidia_client, n_results=8)
        except Exception:
            log.exception("could not answer the question")      #full traceback goes to app.log
            print("The assistant could not answer. See the log for details.")
            continue
        log.debug("question answered in %.1f seconds with %s sources", time.time() - started, len(result["sources"]))

        print("\nAnswer:")
        print(result["answer"])
        print("\nSources:")
        for source in result["sources"]:
            print(f"{source['reference']} {source['destination']} - {source['section']}")
            print(f"URL: {source['source_url']}")


def application(args):
    #1. data: download (only what is stale), parse, chunk, index
    if not args.skip_pipeline:
        code = run_pipeline("refresh" if args.refresh else "startup")
        if code != 0 and not args.refresh:
            log.critical("the data pipeline failed and there is no usable data: exiting")
            sys.exit(1)
        if code != 0:
            log.warning("the refresh had problems (exit code %s): continuing with the data on disk", code)

    #2. what runs on top of the data depends on the environment
    if IS_DEV and not args.serve:
        development_loop()
    else:
        serve()


def main():
    parser = argparse.ArgumentParser(description="Travel Africa application")
    parser.add_argument("--refresh", action="store_true", help="force the data refresh before starting")
    parser.add_argument("--skip-pipeline", action="store_true", help="do not run the data pipeline")
    parser.add_argument("--serve", action="store_true", help="development: start the web server instead of the terminal loop")
    args = parser.parse_args()

    setup_logging()
    log.info("application starting (APP_ENV=%s)", ENVIRONMENT)
    application(args)


if __name__ == "__main__":
    main()
