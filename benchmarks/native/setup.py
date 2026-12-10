"""Build the experimental Cython kernel in place.

    python benchmarks/native/setup.py build_ext --inplace
"""
from Cython.Build import cythonize
from setuptools import setup

setup(
    name="awb-native-bench",
    ext_modules=cythonize(
        "_native.pyx",
        language_level=3,
        compiler_directives={"boundscheck": False, "wraparound": False},
    ),
)
