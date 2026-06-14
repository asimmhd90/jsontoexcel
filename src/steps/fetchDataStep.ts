import { PipelineStep, PipelineContext } from '../types';
import fs from 'fs/promises';
import { S3Client, GetObjectCommand } from '@aws-sdk/client-s3';

const MAX_FILE_SIZE = 50 * 1024 * 1024; // 50MB

function isPrivateIP(ip: string): boolean {
  if (ip === 'localhost') return true;
  if (ip.startsWith('127.')) return true;
  if (ip.startsWith('10.')) return true;
  if (ip.startsWith('192.168.')) return true;
  if (ip.startsWith('169.254.')) return true; // AWS metadata & link-local
  if (/^172\.(1[6-9]|2[0-9]|3[0-1])\./.test(ip)) return true;
  if (ip === '::1' || ip.toLowerCase().startsWith('fc00:') || ip.toLowerCase().startsWith('fd00:') || ip.toLowerCase().startsWith('fe80:')) return true;
  return false;
}

export class FetchDataStep implements PipelineStep {
  private s3Client: S3Client | null = null;

  private getS3Client(): S3Client {
    if (!this.s3Client) {
      this.s3Client = new S3Client({});
    }
    return this.s3Client;
  }

  async execute(context: PipelineContext): Promise<PipelineContext> {
    let rawJson: any;
    const { inputSource } = context;

    if (!inputSource) {
      throw new Error('No inputSource provided in context.');
    }

    if (inputSource.startsWith('s3://')) {
      // AWS S3 Integration
      const url = new URL(inputSource);
      const bucket = url.hostname;
      const key = decodeURIComponent(url.pathname.substring(1)); // Remove leading slash

      try {
        const s3 = this.getS3Client();
        const command = new GetObjectCommand({
          Bucket: bucket,
          Key: key
        });

        const response = await s3.send(command);

        if (response.ContentLength && response.ContentLength > MAX_FILE_SIZE) {
          throw new Error('Security Error: S3 Object exceeds the 50MB file size limit.');
        }

        const text = await response.Body?.transformToString('utf-8');
        if (!text) throw new Error('S3 Object body is empty.');
        
        if (Buffer.byteLength(text) > MAX_FILE_SIZE) {
          throw new Error('Security Error: Downloaded S3 content exceeds the 50MB file size limit.');
        }

        rawJson = JSON.parse(text);
      } catch (err: any) {
        throw new Error(`S3 Fetch Error: ${err.message}`);
      }
    } else if (inputSource.startsWith('http://') || inputSource.startsWith('https://')) {
      const url = new URL(inputSource);
      
      // SSRF Protection: Deny local hostnames and IPs
      if (isPrivateIP(url.hostname)) {
        throw new Error('Security Error: Fetching from internal or private IP addresses is forbidden.');
      }

      // Add AbortController for timeouts
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 10000); // 10 seconds timeout

      try {
        const response = await fetch(inputSource, { signal: controller.signal });
        clearTimeout(timeoutId);

        if (!response.ok) {
          throw new Error(`Failed to fetch URL. Status: ${response.status}`);
        }

        // DoS Protection: Size Limit using headers if available
        const contentLength = response.headers.get('content-length');
        if (contentLength && parseInt(contentLength, 10) > MAX_FILE_SIZE) {
          throw new Error('Security Error: Response exceeds the 50MB file size limit.');
        }

        const text = await response.text();
        if (Buffer.byteLength(text) > MAX_FILE_SIZE) {
          throw new Error('Security Error: Downloaded content exceeds the 50MB file size limit.');
        }

        rawJson = JSON.parse(text);
      } catch (err: any) {
        clearTimeout(timeoutId);
        throw new Error(`Fetch Error: ${err.message}`);
      }

    } else {
      // Local File DoS Protection
      const stats = await fs.stat(inputSource);
      if (stats.size > MAX_FILE_SIZE) {
        throw new Error('Security Error: Local file exceeds the 50MB file size limit.');
      }

      const fileContent = await fs.readFile(inputSource, 'utf-8');
      rawJson = JSON.parse(fileContent);
    }

    return {
      ...context,
      rawJson,
    };
  }
}
