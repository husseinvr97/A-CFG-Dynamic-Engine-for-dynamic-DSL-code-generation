import json
import logging
import os
import time
from tqdm import tqdm
import concurrent.futures
from BandsPlaywright import scrape_band_info_robust

logger = logging.getLogger(__name__)


INPUT_FILE = "GEE_datasets_augmented.json"
OUTPUT_FILE = "GEE_datasets_augmented_threaded.json"
MAX_WORKERS = 5  # Keep this low (5-10) to avoid Google banning your IP

def process_dataset(dataset):
    band_url = dataset.get("asset_url", "")
    if not band_url:
        logger.warning(f"Skipping dataset {dataset.get('id', 'Unknown')}: no asset URL")
        return dataset

    if dataset.get("bands"):
        logger.info(f"Skipping dataset {dataset.get('id', 'Unknown')}: bands already exist")
        return dataset

    try:
        bands = scrape_band_info_robust(band_url)
        if bands:
            dataset["bands"] = bands
            logger.info(f"Successfully scraped bands for dataset: {dataset.get('id', 'Unknown')}")
        else:
            logger.warning(f"No bands found for dataset: {dataset.get('id', 'Unknown')}")
            dataset["bands"] = []

    except Exception:
        logger.exception(f"Error scraping dataset {dataset.get('id', 'Unknown')}")
        dataset['bands'] = []
        return dataset

    time.sleep(0.7)
    return dataset


def run_threaded_augmentation(input_file=INPUT_FILE, output_file=OUTPUT_FILE):
    logger.info(f"Starting multi-threaded scraper (workers: {MAX_WORKERS})...")

    try:
        with open(INPUT_FILE, 'r') as f:
            data = json.load(f)
    except FileNotFoundError:
        logger.exception("Input file not found.")
        return

    start_time = time.time()

    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:

        augmented_datasets = list(tqdm(executor.map(process_dataset, data), total=len(data), unit="dataset"))

    success_count = sum(1 for ds in augmented_datasets if ds.get("bands"))

    end_time = time.time()
    duration = end_time - start_time



    logger.info("=" * 40)
    logger.info(f"DONE! Processed {len(data)} datasets in {duration:.2f} seconds.")
    logger.info(f"Datasets with Bands: {success_count}")
    logger.info("=" * 40)

    with open(OUTPUT_FILE, 'w') as f:
            json.dump(augmented_datasets, f, indent=4)
    logger.info(f"Saved to {OUTPUT_FILE}")

if __name__ == "__main__":
    # Standalone entry point (see ai_assistant/main.py for the same note):
    # this module is also runnable on its own, so it configures the root
    # logger itself rather than depending on app.core.logging_config.
    logging.basicConfig(
        level=os.environ.get("QUERYFLOW_LOG_LEVEL") or logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    run_threaded_augmentation()