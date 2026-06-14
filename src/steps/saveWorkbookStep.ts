import { PipelineStep, PipelineContext } from '../types';
import fs from 'fs/promises';
import { S3Client, PutObjectCommand } from '@aws-sdk/client-s3';

export class SaveWorkbookStep implements PipelineStep {
  private s3Client: S3Client | null = null;

  private getS3Client(): S3Client {
    if (!this.s3Client) {
      this.s3Client = new S3Client({});
    }
    return this.s3Client;
  }

  async execute(context: PipelineContext): Promise<PipelineContext> {
    if (!context.workbook) {
      throw new Error('SaveWorkbookStep requires a workbook in the context.');
    }

    try {
      if ('commit' in context.workbook) {
        await context.workbook.commit();
      } else {
        const isS3 = context.outputPath && context.outputPath.startsWith('s3://');

        if (context.writeToBuffer || isS3) {
          const buffer = await context.workbook.xlsx.writeBuffer();
          context.buffer = buffer as Buffer;

          if (isS3) {
            const url = new URL(context.outputPath!);
            const bucket = url.hostname;
            const key = decodeURIComponent(url.pathname.substring(1));

            const s3 = this.getS3Client();
            const command = new PutObjectCommand({
              Bucket: bucket,
              Key: key,
              Body: context.buffer,
              ContentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            });

            await s3.send(command);
          }
        } else if (context.outputPath) {
          await context.workbook.xlsx.writeFile(context.outputPath);
        }
      }
    } catch (error: any) {
      throw new Error(`Failed to save workbook: ${error.message}`);
    }

    return context;
  }
}
