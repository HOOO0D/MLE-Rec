def evaluate(weights, validation_path, protocol, seed):
    assert protocol["split"] == "validation"
    error = abs(1.0 - weights["weight"])
    return {"mock_score": 1.0 - error, "mock_error": error}
