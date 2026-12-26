"""Use the installed trainer directly. Also sample the final partial interval."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sd-scripts"))
if __name__ == "__main__":
    import moss_image_train_network as m

    class StudioTrainer(m.MossImageNetworkTrainer):
        def sample_images(self, accelerator, args, epoch, global_step, *rest, **kw):
            interval = args.sample_every_n_steps
            if interval and epoch is None and global_step == args.max_train_steps:
                args.sample_every_n_steps = 1
            try:
                return super().sample_images(accelerator, args, epoch, global_step, *rest, **kw)
            finally:
                args.sample_every_n_steps = interval

    parser = m.setup_parser()
    args = parser.parse_args()
    m.args_util.verify_command_line_training_args(args)
    args = m.args_util.read_config_from_file(args, parser)
    if args.attn_mode == "sdpa":
        args.attn_mode = "torch"
    m.replica_trainer.wrap_trainer_class(StudioTrainer, args)().train(args)
