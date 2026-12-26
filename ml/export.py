from typing import Any

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper


def export(model: Any, width: int) -> bytes:
    trees = [tree.tree_ for tree in model.estimators_.flat]
    nodes: list[onnx.NodeProto] = []
    tensors: list[onnx.TensorProto] = []

    def constant(name: str, values: Any, dtype: Any = np.float32) -> str:
        tensors.append(numpy_helper.from_array(np.asarray(values, dtype=dtype), name))
        return name

    def op(name: str, fn: str, *inputs: str, **attrs: Any) -> str:
        nodes.append(helper.make_node(fn, inputs, [name], name=name, **attrs))
        return name

    def branch(indices: list[int], depth: int, name: str) -> str:
        if not depth:
            return constant(name, [[t.value[n, 0, 0] for t, n in zip(trees, indices, strict=True)]])
        cols, cuts, left, right = [], [], [], []
        for tree, n in zip(trees, indices, strict=True):
            leaf = tree.children_left[n] < 0
            cols.append(0 if leaf else tree.feature[n])
            threshold = tree.threshold[n]
            cut = np.float32(threshold)
            if cut > threshold:
                cut = np.nextafter(cut, np.float32(-np.inf))
            cuts.append(cut)
            left.append(n if leaf else tree.children_left[n])
            right.append(n if leaf else tree.children_right[n])
        values = op(name + "_x", "Gather", "x", constant(name + "_ids", cols, np.int64), axis=1)
        test = op(name + "_le", "LessOrEqual", values, constant(name + "_cuts", [cuts]))
        low = branch(left, depth - 1, name + "_l")
        high = branch(right, depth - 1, name + "_r")
        return op(name, "Where", test, low, high)

    leaves = branch([0] * len(trees), 2, "leaves")
    classes = len(model.classes_)
    weights = np.tile(np.eye(classes), (len(model.estimators_), 1)) * model.learning_rate
    op("logits", "MatMul", leaves, constant("weights", weights))
    graph = helper.make_graph(
        nodes,
        "NetDoctor",
        [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1, width])],
        [helper.make_tensor_value_info("logits", TensorProto.FLOAT, [1, classes])],
        tensors,
    )
    bundle = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 16)], ir_version=9)
    onnx.checker.check_model(bundle)
    return bundle.SerializeToString()
