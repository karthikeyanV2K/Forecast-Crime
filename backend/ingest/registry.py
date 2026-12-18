"""Connector registry."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from ingest.csv_connector import CsvConnector
from ingest.url_connector import UrlConnector
from ingest.acled import AcledConnector
from ingest.gdelt import GdeltConnector
from ingest.uk_police import UkPoliceConnector
from ingest.socrata import SocrataConnector
from ingest.ckan import CkanConnector
from ingest.ucdp import UcdpConnector
from ingest.gdacs import GdacsConnector
from ingest.statistics_connector import StatisticsConnector
from ingest.unodc import UnodcConnector
from ingest.eurostat import EurostatConnector
from ingest.fbi import FbiConnector
from ingest.gdelt_history import GdeltHistoryConnector
from ingest.open_crime import OpenCrimeConnector

REGISTRY = {
    "csv": CsvConnector,
    "url": UrlConnector,
    "acled": AcledConnector,
    "gdelt": GdeltConnector,
    "uk_police": UkPoliceConnector,
    "socrata": SocrataConnector,
    "ckan": CkanConnector,
    "ucdp": UcdpConnector,
    "gdacs": GdacsConnector,
    "statistics": StatisticsConnector,
    "unodc": UnodcConnector,
    "eurostat": EurostatConnector,
    "fbi": FbiConnector,
    "gdelt_history": GdeltHistoryConnector,
    "open_crime": OpenCrimeConnector,
}


def get(name):
    cls = REGISTRY.get(name)
    if not cls:
        raise ValueError(f"unknown connector: {name}")
    return cls()
