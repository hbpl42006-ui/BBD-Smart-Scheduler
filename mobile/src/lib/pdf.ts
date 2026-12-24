import { File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';
import { api, describeError } from './client';
import { API_URL } from './config';
import { secureTokens } from './tokens';

/** "Timetable_Mr_Satish_Kumar_Singh_Live_v4.pdf" */
export function pdfFileName(name: string, versionLabel: string) {
  const safe = (text: string) => text.replace(/[^A-Za-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
  return `Timetable_${safe(name) || 'Faculty'}_${safe(versionLabel) || 'Live'}.pdf`;
}

/**
 * Downloads my timetable PDF (the same file the web dashboard and the publish email give) and opens the share sheet,
 * from where it can be opened in a PDF viewer, saved or sent. Throws an Error with a plain message on failure.
 */
export async function downloadMyPdf(fileName: string): Promise<void> {
  try {
    await api.get('/auth/me/'); // refreshes the access token first if it has expired
  } catch (error) {
    throw new Error(describeError(error, 'Could not reach the server.'));
  }
  const token = await secureTokens.getAccess();
  const target = new File(Paths.cache, fileName);
  if (target.exists) target.delete();
  let file: File;
  try {
    file = await File.downloadFileAsync(`${API_URL}/faculty-timetable-page/me/pdf/`, target, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  } catch {
    throw new Error('The PDF could not be downloaded. Check your internet and try again.');
  }
  if (!(await Sharing.isAvailableAsync())) throw new Error(`Saved as ${fileName}, but this phone cannot open the share sheet.`);
  await Sharing.shareAsync(file.uri, { mimeType: 'application/pdf', dialogTitle: 'My timetable PDF', UTI: 'com.adobe.pdf' });
}
