"""Trial-only handoff of a complete ONNX CUDA tensor to CTranslate2."""


class _CudaArray:
    """StorageView borrows the buffer. Hold its owning OrtValue as long as the view."""

    def __init__(self, tensor, rows):
        shape = (rows, 1500, 1280)
        if (tensor.device_name().lower() != "cuda" or tensor.data_type() != "tensor(float16)"
                or tuple(tensor.shape()) != shape or not tensor.data_ptr()):
            raise ValueError("expected a full FP16 encoder output on CUDA")
        self.owner = tensor
        self.__cuda_array_interface__ = {
            "shape": shape, "typestr": "<f2", "data": (tensor.data_ptr(), False),
            "strides": None, "version": 3,
        }


def encode_on_device(session, features):
    import ctranslate2
    import numpy as np

    binding = session.io_binding()
    binding.bind_cpu_input("audio", np.ascontiguousarray(features, dtype=np.float16))
    output, = session.get_outputs()
    binding.bind_output(output.name, device_type="cuda", device_id=0)
    session.run_with_iobinding(binding)
    # The consumer can run on a different CUDA stream.
    binding.synchronize_outputs()
    tensor, = binding.get_outputs()
    view = ctranslate2.StorageView.from_array(_CudaArray(tensor, len(features)))
    if (view.device != "cuda" or view.device_index != 0
            or view.__cuda_array_interface__["data"][0] != tensor.data_ptr()):
        raise RuntimeError("CUDA encoder output was copied or changed device")
    return view
