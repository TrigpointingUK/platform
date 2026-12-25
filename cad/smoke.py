"""Exercise the CAD kernel, SVG import and both export formats in isolation."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import trimesh
from build123d import export_step

from common.export import export_watertight_stl, validate
from models.driver_v1.driver_v1 import build_driver_v1
from models.driver_v1.params import DRIVER


class DriverSmokeTest(unittest.TestCase):
    def test_embossed_driver(self):
        driver = build_driver_v1(knurl=False)
        validate(driver, "driver_v1")
        with TemporaryDirectory() as directory:
            step = Path(directory) / "driver.step"
            stl = Path(directory) / "driver.stl"
            self.assertTrue(export_step(driver, str(step)))
            self.assertGreater(step.stat().st_size, 0)
            export_watertight_stl(driver, stl, "driver_v1")
            mesh = trimesh.load_mesh(stl)
            self.assertTrue(mesh.is_watertight)
            # A skipped SVG leaves a valid solid with a bare plateau.
            self.assertAlmostEqual(
                mesh.bounds[1, 2], 2 * DRIVER.body_half_h + DRIVER.logo_amount,
                delta=0.01,
            )


if __name__ == "__main__":
    unittest.main()
