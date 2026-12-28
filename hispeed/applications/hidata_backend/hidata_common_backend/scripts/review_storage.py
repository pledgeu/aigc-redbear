"""Bounded standalone storage review. No object writes unless explicitly requested."""
import argparse
import json


def review(*, expired_uploads=False, batch_size=100, after_id=0, apply=False):
    if expired_uploads:
        from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
        from applications.hidata_backend.hidata_common_backend.src.service.open_upload_service import cleanup_expired_uploads

        if apply:
            return cleanup_expired_uploads(limit=batch_size, purge_limit=batch_size)
        # Inventory only. A cleanup claim must independently recheck the PUT
        # expiration, signing grace period, links and current lease.
        rows = File.objects.filter(metadata__source="open_platform", metadata__direct_upload__isnull=False)
        return {
            "unverified": rows.filter(status=0).count(),
            "pending_cleanup": rows.filter(status=2, metadata__direct_upload__cleanup__state="pending").count(),
            "manual_review": rows.filter(status=2, metadata__direct_upload__cleanup__state="manual").count(),
        }
    from applications.hidata_backend.hidata_common_backend.src.service.file_purge_service import FilePurgeService

    return FilePurgeService.purge_due_files(dry_run=not apply, batch_size=batch_size, after_id=after_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="删除已无引用并超过保留期的受管对象")
    parser.add_argument("--after-id", type=int, default=0)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--expired-uploads", action="store_true", help="核对直传票据及未完成的对象回收")
    args = parser.parse_args()
    if args.after_id < 0 or not 1 <= args.batch_size <= 1000:
        parser.error("指定非负起始主键及 1 至 1000 的批次大小")
    if args.expired_uploads and args.after_id:
        parser.error("直传清理从最早过期的票据开始，不支持指定起始主键")
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    result = review(**vars(args))
    print(json.dumps({"dry_run": not args.apply, **result}))


if __name__ == "__main__":
    main()
