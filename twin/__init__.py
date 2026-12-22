"""Intersection twin: a SUMO model of a signalized intersection built and checked from BlueCity analytics.

Subpackages: loaders (one module per BlueCity feed), network (build and audit), demand (traffic from counts),
signal (controller and driver decisions at the signal), calibration (margins, statistics, what-if), metrics, safety
(near misses). `model` runs one day, `scoring` holds it against the field, `cli` has the commands.
"""
__version__ = "0.1.0"
