# تثبيت حزم الذكاء الاصطناعي المحلية للـ GPU (PyTorch CUDA + Surya OCR + Qari OCR Transformers)
$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $dir ".venv\Scripts\python.exe"

if (-not (Test-Path $py)) {
    uv venv (Join-Path $dir ".venv") --python 3.11
}

Write-Host "[1/2] Installing PyTorch with CUDA 12.6 support (RTX 4060 GPU)..." -ForegroundColor Cyan
uv pip install --python $py "torch>=2.7,<3" torchvision --index-url https://download.pytorch.org/whl/cu126

Write-Host "[2/2] Installing Surya OCR 0.17.1 + Transformers (Qari OCR) + Accelerate..." -ForegroundColor Cyan
uv pip install --python $py "surya-ocr==0.17.1" "transformers>=4.56.1,<5" accelerate qwen-vl-utils

Write-Host "`nVerifying CUDA GPU & models..." -ForegroundColor Green
& $py -c "import torch, transformers, surya; print('Torch:', torch.__version__, 'CUDA:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU')"
