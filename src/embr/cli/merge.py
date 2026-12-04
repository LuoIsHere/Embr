"""`merge`: the enabled entries of a firmware's current build (checked first, as before a
flash) or of a stored version, as one raw image written to a file; the image is not added
to the library."""

import argparse
import contextlib
import hashlib
import io

from embr.app.flashplan import PlanError
from embr.app.merging import MergeOptions, Merger
from embr.cli import session
from embr.cli.output import AddCommand, CliError, Output, posix
from embr.cli.select import (
    add_target,
    add_version_choice,
    address_arg,
    chosen_build,
    output_file,
)
from embr.core.flasher.merge import MergeError


def add(command: AddCommand) -> None:
    merge = command("merge", "merge a firmware into one image file (not added to the library)")
    add_target(merge)
    add_version_choice(merge)
    merge.add_argument("-o", "--output", required=True, metavar="FILE", help="the image file")
    merge.add_argument(
        "--offset",
        type=address_arg,
        default=0,
        metavar="A",
        help="flash address the image starts at (default 0x0)",
    )
    merge.add_argument("--pad", action="store_true", help="pad the image to the flash size")
    merge.add_argument("--force", action="store_true", help="replace an existing FILE")
    merge.set_defaults(run=run_merge)


def run_merge(options: argparse.Namespace, out: Output) -> int:
    output = output_file(options.output, options.force)
    with session.data() as data:
        firmware, version, _status = chosen_build(options, data)
        merger = Merger(data.context, data.tracker)
        merge_options = MergeOptions(
            target_offset=options.offset, pad_to_flash_size=options.pad, add_to_list=False
        )
        said = io.StringIO()  # esptool prints its own lines; stdout holds only the result
        try:
            with contextlib.redirect_stdout(said):
                chip = merger.chip_for(firmware)
                command = merger.command_for(firmware, output, merge_options)
                merger.merge_firmware(firmware, output, merge_options)
        except (PlanError, MergeError) as exc:
            raise CliError("failed", f"{firmware.name}: {exc}") from exc
        finally:
            for line in said.getvalue().splitlines():
                out.progress(line)
        image = output.read_bytes()
        result = {
            "output": posix(output),
            "size": len(image),
            "sha256": hashlib.sha256(image).hexdigest(),
            "version": version.seq if version is not None else None,
            "git_commit": version.git_commit if version is not None else None,
            "chip": chip,
            "offset": options.offset,
            "padded": bool(options.pad),
            "command": command,
        }
        name = firmware.name + (f" #{version.seq}" if version is not None else "")
        text = f"Merged {name} into {posix(output)} ({len(image):,} bytes)"
        return out.result(result, text)
