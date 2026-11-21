"""Registered readout adapters must work in direct and nested composition."""

import inspect
import unittest
from dataclasses import dataclass
from unittest.mock import patch

import numpy as np

from McUtils.Readouts import (
    Readout, ReadoutAdapter, ReadoutArray, ReadoutFields, ReadoutPlot, ReadoutSection,
    ReadoutScene, ReadoutText, as_readout_node, readout_section, register_readout, to_readout,
)


class _Value:
    def __init__(self, value):
        self.value = value


class _ValueReadout(ReadoutAdapter):
    readout_id = "registered"
    readout_title = "Registered value"

    @readout_section("summary")
    def readout_summary(self, ctx):
        return ReadoutFields({"value": self.obj.value}, id="values")


class ReadoutDispatchTests(unittest.TestCase):
    def setUp(self):
        # Restore all registrations after each test, including overrides of built-in types.
        registry = inspect.getmodule(register_readout)._ADAPTERS
        guard = patch.dict(registry)
        guard.start()
        self.addCleanup(guard.stop)

    def assert_value(self, node, value):
        fields = [n for _, n in node.walk() if isinstance(n, ReadoutFields)]
        self.assertEqual(len(fields), 1)
        self.assertEqual(fields[0].data["value"].value, value)

    def test_registered_adapter_used_by_all_composition_entry_points(self):
        register_readout(_Value, _ValueReadout)
        obj = _Value(42)
        self.assert_value(to_readout(obj), 42)
        for compose in (as_readout_node, Readout, ReadoutSection, ReadoutSection.compose):
            with self.subTest(compose=compose):
                self.assert_value(compose(obj), 42)

    def test_registered_adapter_overrides_method_and_native_display_detection(self):
        class MethodValue(_Value):
            def to_readout(self):
                raise AssertionError("instance method should not be used")

        class DisplayValue(MethodValue):
            backend = "matplotlib"
            figure = object()

            def savefig(self, *args, **kwargs):
                raise AssertionError("native view should not be used")

        register_readout(MethodValue, _ValueReadout)
        for cls in (MethodValue, DisplayValue):
            with self.subTest(type=cls.__name__):
                self.assert_value(as_readout_node(cls(42)), 42)

    def test_inherited_adapter_can_be_registered_by_lazy_suffix(self):
        class Derived(_Value):
            pass

        register_readout(_Value.__qualname__, f"{__name__}:_ValueReadout")
        self.assert_value(as_readout_node(Derived(42)), 42)

    def test_ready_made_readout_preserves_embedding_options_and_state(self):
        state = {"selected": 0}
        source = Readout(
            ReadoutSection(ReadoutFields({"value": 42}), id="summary"),
            id="source", title="Source", state=state, bind={"selection": "selected"},
        )
        register_readout(_Value, lambda obj: source)
        node = as_readout_node(_Value(42), id="embedded", title="Embedded")
        self.assertEqual((node.id, node.title), ("embedded", "Embedded"))
        self.assertIs(node.state, state)
        self.assertEqual(node.bind, source.bind)
        self.assertIs(node.children[0], source.children[0].children[0])
        self.assertEqual((source.id, source.title), ("source", "Source"))

    def test_dispatch_false_bypasses_adapter_and_instance_method(self):
        class Text(str):
            def to_readout(self):
                raise AssertionError("instance method should not be used")

        def forbidden(obj):
            raise AssertionError("adapter should not be used")

        register_readout(Text, forbidden)
        node = as_readout_node(Text("raw text"), dispatch=False)
        self.assertIsInstance(node, ReadoutText)
        self.assertEqual(node.text, "raw text")

    def test_view_adapter_can_embed_its_underlying_view_without_recursion(self):
        class Graphics:
            backend = "matplotlib"
            figure = object()

            def savefig(self, *args, **kwargs):
                raise AssertionError("view must remain lazy")

        class ViewAdapter(ReadoutAdapter):
            @readout_section("view")
            def readout_view(self, ctx):
                return as_readout_node(self.obj, dispatch=False)

        register_readout(Graphics, ViewAdapter)
        obj = Graphics()
        node = as_readout_node(obj)
        self.assertIsInstance(node, ReadoutSection)
        self.assertIsInstance(node.children[0], ReadoutPlot)
        self.assertIs(node.children[0].get_graphics(), obj)

    def test_existing_nodes_pass_through_before_adapter_dispatch(self):
        def forbidden(obj):
            raise AssertionError("existing node should not be adapted")

        register_readout(ReadoutText, forbidden)
        text = ReadoutText("kept")
        self.assertIs(as_readout_node(text), text)
        register_readout(Readout, forbidden)
        self.assertIs(as_readout_node(Readout(text)).children[0], text)

    def test_nested_record_fields_use_adapters_before_generic_conversions(self):
        @dataclass
        class Data:
            value: int

        class Mapping(dict):
            value = 42

        class Sequence(list):
            value = 42

        class Scalar(int):
            value = 42

        values = (_Value(42), Data(42), Mapping(), Sequence(), Scalar(42))
        for value in values:
            register_readout(type(value), _ValueReadout)
            with self.subTest(type=type(value).__name__):
                readout = to_readout({"child": value})
                self.assert_value(readout, 42)
                self.assertEqual(readout["contents/child"].title, "child")

    def test_nested_dataclass_method_precedes_generic_fields(self):
        @dataclass
        class Data:
            value: int

            def to_readout(self):
                return _ValueReadout(_Value(self.value + 1)).to_readout()

        readout = to_readout({"child": Data(42)})
        self.assert_value(readout, 43)
        self.assertEqual(readout["contents/child"].title, "child")

    def test_class_objects_do_not_call_instance_methods(self):
        class Data:
            def to_readout(self):
                raise AssertionError("instance method should not be used on a class")

        node = as_readout_node(Data)
        self.assertIsInstance(node.children[0], ReadoutText)
        readout = to_readout({"class": Data}, strict=True)
        self.assertEqual(readout["contents"].children[0].data["class"].value, "type")

    def test_unregistered_native_values_keep_their_node_types(self):
        self.assertIsInstance(as_readout_node("text"), ReadoutText)
        self.assertIsInstance(as_readout_node(np.arange(3)), ReadoutArray)

    def test_native_x3d_scene_is_preserved_until_an_adapter_is_registered(self):
        from McUtils.Plots import X3D, X3DScene, X3DSphere

        scene = X3D(X3DScene(X3DSphere([0, 0, 0], radius=.5)), include_mathjax=False)
        self.assertIsInstance(as_readout_node(scene), ReadoutScene)
        register_readout(X3D, lambda obj: _ValueReadout(_Value(42)))
        self.assert_value(as_readout_node(scene), 42)

    def test_adapter_errors_are_not_hidden_by_generic_fallback(self):
        def broken(obj):
            raise ValueError("adapter failed")

        register_readout(_Value, broken)
        with self.assertRaisesRegex(ValueError, "adapter failed"):
            as_readout_node(_Value(42))


    def test_top_level_record_rows_render_as_a_table(self):
        rows = [dict(method="NEB", converged=False, force_error=0.0018),
                dict(method="Saddle", converged=True, force_error=0.00001)]
        node = to_readout(rows, strict=True)
        self.assertNotIn("list: [", node.to_text())
        self.assertIn("<table", node.to_html())
        values, _ = node.to_data()
        def find_method(obj):
            if isinstance(obj, dict):
                if "method" in obj: return obj
                for value in obj.values():
                    found = find_method(value)
                    if found is not None: return found
        table = find_method(values)
        self.assertIsNotNone(table)
        self.assertEqual(list(table["method"]), ["NEB", "Saddle"])
        self.assertEqual(list(table["converged"]), [False, True])

    def test_top_level_nested_neb_record_keeps_the_full_result(self):
        row = dict(pair=["minimum_00", "minimum_01"], method="NEB", converged=False,
                   force_error=0.0018462350190869565,
                   padding="a long explanatory note " * 20,
                   reverse_saddle_barrier_kcal_mol=1.3772610283778068,
                   connectivity_verified=True)
        node = to_readout([row], strict=True)
        text = node.to_text()
        self.assertNotIn("list: [", text)
        self.assertIn("connectivity verified", text.lower())
        self.assertIn("reverse saddle barrier", text.lower())
        values, _ = node.to_data()
        def find_reverse(obj):
            if isinstance(obj, dict):
                if "reverse_saddle_barrier_kcal_mol" in obj: return obj
                for value in obj.values():
                    found = find_reverse(value)
                    if found is not None: return found
        result = find_reverse(values)
        self.assertIsNotNone(result)
        self.assertEqual(result["reverse_saddle_barrier_kcal_mol"], row["reverse_saddle_barrier_kcal_mol"])
        self.assertTrue(result["connectivity_verified"])

if __name__ == "__main__":
    unittest.main()
