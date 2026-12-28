/** A live submit may still be saving its Canvas node or uploading its image. */
const submittingKeys = new Set<string>()

export const beginImageToolSubmission = (key: string) => submittingKeys.add(key)
export const endImageToolSubmission = (key: string) => submittingKeys.delete(key)
export const isImageToolSubmissionActive = (key: string) => submittingKeys.has(key)
