import Foundation

/// The local color exercise accepts only whole commands, never partial ASR hypotheses.
public enum NextingCommand: Equatable, Sendable {
    public enum Color: String, Sendable { case blue, red }
    case click(Color, repeatClicks: Bool)
    case stop

    public init?(_ text: String) {
        let phrase = text.trimmingCharacters(in: .whitespacesAndNewlines.union(.punctuationCharacters))
        switch phrase {
        case "停止", "停下", "取消": self = .stop
        case "点击蓝色方块", "点蓝色方块", "改点蓝色方块": self = .click(.blue, repeatClicks: false)
        case "点击红色方块", "点红色方块", "改点红色方块": self = .click(.red, repeatClicks: false)
        case "连续点击蓝色方块", "一直点击蓝色方块": self = .click(.blue, repeatClicks: true)
        case "连续点击红色方块", "一直点击红色方块": self = .click(.red, repeatClicks: true)
        default: return nil
        }
    }
}
