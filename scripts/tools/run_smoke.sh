#!/usr/bin/env bash
# MOSS-Image LoRA 冒烟测试：3 张图 / 512px / 12 步
# 底模 = miaomiaoHaremMOSS_baseV11_int8（F16 未量化部分，非 convrot 命名）
set -u
cd "F:/Program/MossTrain/sd-scripts"

unset HTTPS_PROXY HTTP_PROXY http_proxy https_proxy
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export TOKENIZERS_PARALLELISM=false

PY="../.venv/Scripts/python.exe"

"$PY" moss_image_train_network.py \
  --pretrained_model_name_or_path="F:/StableDiffusionLighter/models/diffusion_models/MOSS/miaomiaoHaremMOSS_baseV11_int8.safetensors" \
  --text_encoder="F:/Program/MossTrain/models/text_encoders/qwen3.5_9b_int8_convrot.safetensors" \
  --vae="F:/StableDiffusionLighter/models/VAE/flux2-vae_small.safetensors" \
  --tokenizer_cache_dir="F:/Program/MossTrain/models/tokenizer" \
  --dataset_config="F:/Program/MossTrain/scripts/tools/dataset_smoke.toml" \
  --output_dir="F:/Program/MossTrain/output" \
  --output_name="moss_smoke_test" \
  --save_model_as=safetensors \
  --network_module=networks.lora_generic \
  --network_dim=16 \
  --network_train_unet_only \
  --learning_rate=1e-4 \
  --optimizer_type="AdamW8bit" \
  --lr_scheduler="constant" \
  --timestep_sampling="truncated_logit_normal" \
  --logit_mean=-1.09 \
  --logit_std=0.95 \
  --discrete_flow_shift=1.0 \
  --max_train_steps=12 \
  --mixed_precision="bf16" \
  --gradient_checkpointing \
  --blocks_to_swap=20 \
  --text_encoder_blocks_to_swap=32 \
  --cache_latents \
  --cache_latents_to_disk \
  --cache_text_encoder_outputs \
  --cache_text_encoder_outputs_to_disk \
  --max_data_loader_n_workers=2 \
  --persistent_data_loader_workers \
  --logging_dir="F:/Program/MossTrain/output/logs" \
  --log_with=tensorboard \
  --seed=42
