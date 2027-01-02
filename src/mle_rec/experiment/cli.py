"""Pure CLI grammar and independent release staging before importing the selected core."""


def parse(parser, profiles):
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("check", "verify the core, Git and dependencies"),
        ("plan", "inspect a profile and its frozen prices without starting"),
        ("freeze", "freeze a new synthetic or independently staged live batch"),
        ("baseline", "train only the original model in a frozen batch"),
        ("run", "run a new demo or start a frozen batch"),
        ("resume", "resume a checked batch from its durable state"),
        ("continue", "legacy demo continuation from an untouched baseline"),
        ("status", "inspect the batch and its remaining budget offline"),
        ("seal", "verify completed work and publish the development report offline"),
        ("results", "recompute and verify the saved development report offline"),
    ):
        cmd = commands.add_parser(name, help=text, allow_abbrev=False)
        cmd.set_defaults(live=False)
        if name not in ("check", "continue"):
            cmd.add_argument("--live", action="store_true", help="select runs/live-<name>, never implied")
        if name not in ("check", "plan"):
            cmd.add_argument("--name", required=True)
        if name in ("plan", "freeze", "run"):
            cmd.add_argument("--experiment", choices=profiles)
        if name == "run":
            cmd.add_argument("--baseline-only", action="store_true")
        if name in ("freeze", "run", "resume", "baseline"):
            cmd.add_argument("--price-date", help="reviewed Beijing date YYYY-MM-DD")
            if name == "freeze":
                cmd.add_argument("--price-calendar", choices=("regular", "cn-holiday"))
                cmd.add_argument("--review-pricing", help="pricing version reviewed against current rates")
            else:
                cmd.add_argument("--authorize-live", action="store_true")
                cmd.add_argument("--approve-batch", help="independently approved batch SHA-256")
                cmd.add_argument("--attest-controls", action="store_true",
                                 help="operator confirms isolation and external cost controls")
    args = parser.parse_args()
    if args.command in ("freeze", "run", "resume", "baseline"):
        flags = ([args.price_date, args.price_calendar, args.review_pricing] if args.command == "freeze"
                 else [args.price_date, args.authorize_live, args.approve_batch, args.attest_controls])
        if args.live:
            if not all(flags) or (args.command == "freeze" and not args.experiment):
                parser.error("live operation requires explicit review or execution approvals")
            if args.command == "run" and args.experiment:
                parser.error("live run uses the approved frozen configuration only")
        elif any(x is not None and x is not False for x in flags):
            parser.error("simulation rejects live options")
    return args


def stage(folder, files):
    """Stage only verified bytes. The operator supplies an isolated public input directory."""
    public = folder / "public"
    if public.resolve() != public or not public.is_dir() or (folder / "batch").exists():
        raise ValueError("expected a fresh public input directory")
    for name in ("task.yaml", "commitment.json", "train.tsv", "search.tsv", "confirm.tsv"):
        path = public / name
        if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("invalid public file")
    source = folder / "source"
    source.mkdir()
    for name, raw in files.items():
        dest = source / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as stream:
            stream.write(raw)
