import logging
import os
import GEEQueryAssistant
import ThreadScrapper

logger = logging.getLogger(__name__)


def run_assistant(query: str = None):

    input_json = "gee_catalog.json"
    augmented_json = "GEE_datasets_augmented_threaded.json"

    # Optimization: Only run scraping if the augmented file doesn't exist
    if not os.path.exists(augmented_json):
        logger.info("Augmented data not found. Starting scraper...")
        ThreadScrapper.run_threaded_augmentation(
            input_file=input_json,
            output_file=augmented_json
        )
    else:
        logger.info("Found existing augmented data. Skipping scraper.")

    # Initialize Assistant
    assistant = GEEQueryAssistant.GEEQueryAssistant(
        json_path=augmented_json, # Ensure path is correct
        persist_directory="./chroma_db_v2"
    )
    return assistant.generate_sql(query)


if __name__ == "__main__":
    # Standalone entry point: this module can be run directly
    # (`python ai_assistant/main.py`), separate from the main QueryFlow GUI
    # (main.py / app.core.logging_config.configure_logging), so it configures
    # its own root logging here rather than depending on the app package.
    logging.basicConfig(
        level=os.environ.get("QUERYFLOW_LOG_LEVEL") or logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    run_assistant()