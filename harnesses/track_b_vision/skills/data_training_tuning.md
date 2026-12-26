# Track B Skill: Layer 1 — Vision Data & Training Optimization

Use this skill when `axis_id` is `"data_and_training"` (`tracks/track_b_vision/data_augment.py`, `tracks/track_b_vision/train_vision.py`). Track B has **no prompt layer** and **no export/deployment layer**.

## Guidelines

1. **Data Cleaning, Augmentation & Short Concept Phrases (`data_augment.py`)**:
   - Tune label quality denoising (`denoise_score_floor`), class-imbalance power (`class_balance_power`), hard-case mining, small-object oversampling, **Mosaic / MixUp / CutMix** (`mosaic_prob`, `mixup_prob`, `cutmix_prob`), occlusion cutout, geometric & photometric transforms, and multi-scale resolution bounds (`multi_scale_min_ratio`).
   - For SAM 3 / SigLIP short concept-phrase inputs, normalize atomic noun phrases and balanced positive/negative concept pairs (`concept_phrase_max_words`, `neg_concept_ratio`) strictly inside data engineering—never add a prompt or harness layer.
2. **Training Strategy & Regularization (`train_vision.py`)**:
   - Calibrate pretrained transfer strategy, **training mode** (`full_ft`, `peft_lora`, `peft_adapter`), and **learning paradigm** (`supervised`, `reinforcement`, `unsupervised`, `self_supervised`).
   - Adjust layerwise LR (`backbone_lr_mult`), Backbone & text-encoder freeze/unfreeze rhythm (`freeze_backbone_epochs`, `freeze_text_encoder_epochs`; default freeze SAM 3 ~848M shared backbone + text encoder on 24–32GB GPUs), `drop_path_rate`, **EMA** decay, warmup fraction, gradient clipping, **AMP** (`use_amp`), pseudo-label threshold, and contrastive temperature purely in memory without file I/O.
