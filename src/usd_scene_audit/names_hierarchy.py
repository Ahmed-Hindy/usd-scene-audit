"""Focused OpenUSD naming and hierarchy audit for a composed stage."""

from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path

from pxr import Usd, UsdGeom, UsdShade

from usd_scene_audit.common import (
    BASE_CONTAINER_NAMES,
    MAX_EXAMPLES,
    CheckErrorLog,
    add_example,
    normalized_path,
    open_stage,
    prims_with_prototypes,
)
from usd_scene_audit.naming_policy import load_naming_policy as load_naming_policy, validate_naming_policy
