"""Validate the CUDA handoff independently of the speech models."""
import argparse
import gc
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import weakref

import pytest


@pytest.fixture(autouse=True)
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))


def tensor():
    return SimpleNamespace(device_name=lambda: "cuda", data_type=lambda: "tensor(float16)",
                           shape=lambda: [2, 1500, 1280], data_ptr=lambda: 1234)


def test_device_output_requires_stable_and_opt_in(monkeypatch):
    np = pytest.importorskip("numpy")
    pytest.importorskip("ctranslate2")
    import device_output
    from asr_trial import trial_arguments, trial_model
    from edith_voice.worker import model_arguments
    from large_engine import FusedEncoder

    parser = argparse.ArgumentParser()
    model_arguments(parser)
    trial_arguments(parser)
    with pytest.raises(SystemExit):
        trial_model(parser, parser.parse_args(["--model", "unused", "--trial-device-output"]), None)
    encoder = FusedEncoder.__new__(FusedEncoder)
    encoder.session = Mock()
    assert not encoder.device_output
    encoder.device_output = True
    handoff = Mock(return_value="borrowed")
    monkeypatch.setattr(device_output, "encode_on_device", handoff)
    data = np.zeros((2, 128, 3000), dtype=np.float32)
    assert encoder(data) == "borrowed"
    handoff.assert_called_once_with(encoder.session, data)
    encoder.session.run.assert_not_called()


@pytest.mark.parametrize("field,value", [("device_name", "cpu"), ("data_type", "tensor(float)"),
                                         ("shape", [1, 1500, 1280]), ("data_ptr", 0)])
def test_reject_wrong_placement_or_layout(field, value):
    from device_output import _CudaArray

    output = tensor()
    setattr(output, field, lambda: value)
    with pytest.raises(ValueError, match="encoder output"):
        _CudaArray(output, 2)


def test_device_binding_synchronizes_before_export(monkeypatch):
    np = pytest.importorskip("numpy")
    ct = pytest.importorskip("ctranslate2")
    from device_output import encode_on_device

    session = Mock()
    bound = session.io_binding.return_value
    session.get_outputs.return_value = [SimpleNamespace(name="result")]
    bound.get_outputs.return_value = [tensor()]
    view = SimpleNamespace(device="cuda", device_index=0,
                           __cuda_array_interface__={"data": (1234, False)})

    def borrow(array):
        bound.synchronize_outputs.assert_called_once_with()
        assert array.owner is bound.get_outputs.return_value[0]
        assert array.__cuda_array_interface__["shape"] == (2, 1500, 1280)
        return view

    monkeypatch.setattr(ct, "StorageView", SimpleNamespace(from_array=borrow))
    data = np.zeros((2, 128, 3000), dtype=np.float32)
    assert encode_on_device(session, data) is view
    assert bound.bind_cpu_input.call_args.args[1].dtype == np.float16
    bound.bind_output.assert_called_once_with("result", device_type="cuda", device_id=0)
    session.run_with_iobinding.assert_called_once_with(bound)
    session.run.assert_not_called()
    bound.copy_outputs_to_cpu.assert_not_called()
    bound.reset_mock()
    view.__cuda_array_interface__["data"] = (5555, False)
    with pytest.raises(RuntimeError, match="copied"):
        encode_on_device(session, data)


@pytest.mark.skipif(os.getenv("EDITH_TEST_CUDA_HANDOFF") != "1", reason="requires local CUDA 0")
def test_real_borrow_survives_collection_and_releases_owner():
    import ctranslate2 as ct
    import numpy as np
    import onnxruntime as ort
    from device_output import _CudaArray

    data = np.arange(1500 * 1280, dtype=np.int32).reshape(1, 1500, 1280) % 157
    output = ort.OrtValue.ortvalue_from_numpy(data.astype(np.float16), "cuda", 0)
    owner = weakref.ref(output)
    view = ct.StorageView.from_array(_CudaArray(output, 1))
    assert view.__cuda_array_interface__["data"][0] == output.data_ptr()
    del output
    gc.collect()
    assert owner() is not None
    np.testing.assert_array_equal(np.asarray(view.to_device(ct.Device.cpu)), data)
    del view
    gc.collect()
    assert owner() is None


@pytest.mark.skipif(os.getenv("EDITH_TEST_CUDA_HANDOFF") != "1", reason="requires local CUDA 0")
def test_real_binding_matches_onnx_host_output():
    import ctranslate2 as ct
    import numpy as np
    import onnxruntime as ort
    from onnx import TensorProto, helper
    from device_output import encode_on_device

    shape = ["rows", 1500, 1280]
    inputs = [helper.make_tensor_value_info("audio", TensorProto.FLOAT16, shape)]
    outputs = [helper.make_tensor_value_info("encoded", TensorProto.FLOAT16, shape)]
    graph = helper.make_graph([helper.make_node("Relu", ["audio"], ["encoded"])],
                              "gpu-test", inputs, outputs)
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)], ir_version=9)
    options = ort.SessionOptions()
    options.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
    session = ort.InferenceSession(model.SerializeToString(), options, providers=["CUDAExecutionProvider"])
    samples = np.linspace(-1, 1, 2 * 1500 * 1280, dtype=np.float32).reshape(2, 1500, 1280)
    # Hold onto the first result across a second call with a different shape.
    views = [encode_on_device(session, samples[:n]) for n in (2, 1)]
    for n, view in zip((2, 1), views, strict=True):
        expected, = session.run(None, {"audio": samples[:n].astype(np.float16)})
        np.testing.assert_array_equal(np.asarray(view.to_device(ct.Device.cpu)), expected)
